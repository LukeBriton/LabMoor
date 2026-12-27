import {call,LocalError,pair} from "./api.js";
import {browserButton, browserPanel, copyReturnURL, manageBrowser, returnHelp} from "./browser.js";
import {agent,mailbox,shareOptions} from "./agent.js";
import {
  button, byId, explain, html, icon, link, mount, short, stamp, status, toggleZone, zone
} from "./common.js";
import {checkedInputs,compose,fileSelection,goToField,initial,preview,readForm,referenceSelection} from "./compose.js";
import {dashboard,nodes,projects,diagnostics,edition} from "./dashboard.js";
import {batch,checkObject,library,matchesReview,objectReport,sameBatch,scope,resources,resourceRows} from "./library.js";
import {
  authorize,copy,editDraft,eventDialog,failure,help,notice,open,recipeName,reportDialog,reviewRegistration,variantValues,verification,
  selectNodes,reviewNodes,observedNodes,snapshotDialog,reviewLocation,savedLocation,
  priorityDialog,organizeDialog,retryDialog,localDownload,closeSharing,editArguments,
  resourceDialog,useResourceDialog,closeStudy
} from "./dialogs.js";
import {selection} from "./templates.js";
import {Transfers} from "./transfer.js";
import {connectTraining,followMinutes} from "./training.js";
import {LogPages} from "./logbook.js";
import {inspectSample,rows as sampleRows} from "./metrics.js";
import {experiment,experiments,filtered,filters,logText,queue} from "./experiments.js";
import {comparison,tray} from "./compare.js";
import * as recovery from "./recovery.js";
import * as matrix from "./matrix.js";
import * as saved from "./reportlibrary.js";

/** @type {Record<Page,string>} */
const titles={"saved-reports":"已保存报告","saved-report":"历史报告复核",home:"工作台总览",new:"新建实验",runs:"实验记录",detail:"实验详情",matrix:"参数矩阵",
  nodes:"节点与环境",projects:"项目",compare:"结果对比",queue:"实验队列",resources:"环境与资源",
  sync:"同步中心",results:"结果与检查点",agent:"Agent 与 MCP",diagnostics:"诊断与设置",recovery:"预留核对"};
/** @type {[Page,string,string][]} */
const routes=[
  ["home","home","总览"],["new","plus","新建实验"],["queue","list","实验队列"],
  ["runs","flask","实验记录"],["compare","compare","结果对比"],
  ["results","box","结果与检查点"],["sync","down","同步中心"],["saved-reports","chart","已保存报告"],
  ["nodes","nodes","计算节点"],["resources","chip","环境与资源"],["projects","source","项目与源码"],
  ["recovery","shield","预留核对"],["agent","log","Agent 与 MCP"],["diagnostics","settings","诊断与设置"]
];
const shell=byId("shell");
const modal=/** @type {HTMLDialogElement} */ (byId("dialog"));
/** @type {Dashboard} */
let data;
/** @type {NavState} */
let route={page:"home",key:"",pane:"overview"};
/** @type {Settings|null} */
let draft=null;
/** @type {SourceSelection|null} */
let base=null;
let revision=0;
/** @type {InputReview|null} */
let inputReview=null;
/** @type {Plan|null} */
let plan=null;
/** @type {{id:string,member:string}|null} */
let matrixOrigin=null;
/** @type {DraftPage|null} */
let archive=null;
/** @type {QueueFilter} */
let queueQuery={scope:"active",page:0,priority:null,project:null};
/** @type {(string|null)[]} */
let cursors=[null];
/** @type {Detail|null} */
let detail=null;
/** @type {Comparison|null} */
let comparisons=null;
let differences=false;
/** @type {string[]} */
let selected=[];
/** @type {"stdout"|"stderr"} */
let stream="stdout";
let query="";
const pages=new LogPages();
/** @type {Map<string,string>} */
const sources=new Map();
// Local metric preferences only. Never queue actions that can dispatch remote work.
/** @type {Map<string,string>} */
const pendingSources=new Map();
let filter=filters();
const resourceFilter={query:"",kind:"",node:""};
/** @type {SyncPage|null} */
let files=null;
/** @type {string|null} */
let fileRun=null;
/** @type {string|null} */
let fileProject=null;
/** @type {Inbox|null} */
let messages=null;
let busy=false;
let connected=false;
let diagnosing=false;
let deferred=false;
let due=false;
let clock=0;
const transfers=new Transfers({
  task,occupied:()=>busy || modal.open,
  viewing:run=>{
    const page=currentRoute();
    return connected && ((page.page==="detail" && page.key===run) ||
      (["sync","results"].includes(page.page) && page.page===route.page && page.key===route.key &&
        (!fileRun || fileRun===run) && (!fileProject ||
          data.runs.some(row=>row.run===run && row.project_scope===fileProject))));
  },
  reload:refreshTransfer
});

/** @param {Page} page */
const savedPage=page=>page==="saved-report" || page==="saved-reports";

function menu() {
  const current=savedPage(route.page)?"saved-reports":route.page==="detail"?"runs":route.page==="matrix"?"queue":route.page;
  const index=current==="recovery" || savedPage(current)?null:data;
  return html`<aside class="sidebar" id="sidebar">
    <a href="#home" class="brand"><img src="/mark.svg" alt="" width="33" height="33">
      <span>LabMoor</span></a>
    <nav aria-label="主导航">${routes.map(([key,glyph,name],i)=>html`
      ${(i===0 || i===5 || i===8 || i===11) && html`<p>${i===0?"实验":i===5?"文件":i===8?"资源":"工具"}</p>`}
      <a href="#${key}" class="nav-item" aria-current="${key===current?"page":"false"}">
        ${icon(glyph,19)}${name}
        ${index && key==="runs" && index.counts.running>0 && html`<span class="nav-count">${index.counts.running}</span>`}
        ${index && key==="queue" && index.queue.active>0 && html`<span class="nav-count">${index.queue.active}</span>`}
        ${index && key==="sync" && index.sync.saved>0 && html`<span class="nav-count">${index.sync.saved}</span>`}
      </a>`)}</nav>
    <div class="nav-foot">
      ${browserButton()}
      ${button("theme",document.documentElement.dataset.theme==="dark"?"浅色":"深色","","nav-item")}
      <button type="button" class="nav-item" data-action="help">${icon("help",19)}使用指南</button>
      <div class="local"><span></span><div><b>本机控制端 · ${index?edition(index):savedPage(current)?"报告回查":"只读核对"}</b>
        <small>LabMoor ${index?.controller_version}</small></div></div>
    </div></aside>
    <button class="scrim" data-action="menu" type="button" aria-label="收起导航" tabindex="-1"></button>`;
}

function content() {
  switch(route.page) {
    case "home":return dashboard(data);
    case "saved-reports":return saved.content(null);
    case "saved-report":return saved.content(route.key);
    case "recovery":return recovery.content(route.key);
    case "matrix":return matrix.content(route.key);
    case "queue":return queue(data,archive,cursors.length);
    case "resources":return resources(data,resourceFilter);
    case "sync":
    case "results":return files?library(data,files,route.page==="sync"):html`<section class="panel pad" role="alert">
      <h2>原实验范围无法核对</h2><p>登记或实验记录已变化，已停止后续读取。请核对项目或重新选择范围。</p>
      <div class="actions">${link("projects","查看项目","source")}${button("task-clear","清除筛选")}</div></section>`;
    case "agent":return messages?agent(data,messages):html``;
    case "diagnostics":return diagnostics(data);
    case "nodes":return nodes(data,route.key);
    case "projects":return projects(data);
    case "new":return compose(data,draft ||= initial(data),plan,base);
    case "runs":return experiments(data,filter,selected,route.key==="plans",archive,cursors.length);
    case "detail":return detail?experiment(data,detail,route.pane,stream,query,pages.view(detail.logs[stream])):html``;
    case "compare":return comparison(data,comparisons,differences);
  }
}

function render() {
  const title=titles[route.page];
  document.title=title+" · LabMoor";
  const runs=route.page==="detail";
  const checking=route.page==="recovery";
  const composing=route.page==="new";
  const current=runs?detail?.source.plan:composing?plan?.id:null;
  const related=current && (matrixOrigin?.member===current?matrixOrigin.id:matrix.related(current));
  const top=html`<div class="toolbar">
    <div class="inline"><button class="icon-btn mobile-menu" id="menu-open" data-action="menu"
      aria-controls="sidebar" aria-expanded="false" type="button" aria-label="展开导航">${icon("menu",20)}</button>
      <span class="crumb">${runs?link("runs","实验记录","back"):"研究工作台"}</span>
      ${icon("right",14)}<strong>${runs && detail ? short(detail.run):title}</strong></div>
    <div class="tools">
      <span class="micro" id="as-of">${checking || savedPage(route.page)?"仅本机记录":"台账读取于 "+stamp(data.at,true).slice(11)}</span>
      ${button("theme",document.documentElement.dataset.theme==="dark"?"浅色":"深色","","subtle small")}
      ${button("zone",zone(),"","subtle small")}
      ${button("reload","读取台账","refresh","small","",false,"只重新读取本机记录，不连接远端")}
    </div>
  </div>`;
  mount(shell,html`${menu()}<div class="workspace">${top}
    <main id="main" tabindex="-1">
      <header class="page-heading"><h1>${title}</h1>
        ${savedPage(route.page)?(route.page==="saved-report"?link("saved-reports","返回报告目录","back","btn"):null):
          checking ? (route.key?link("recovery","返回预留列表","back","btn"):null) :
          route.page==="matrix"?link("queue","返回实验队列","back","btn"):
          composing ? button("help","配置说明","help","subtle") :
          link("new","新建实验","plus","btn primary")}
      </header>
      ${related && link("matrix/"+related,"返回矩阵记录","back","text-link matrix-back")}
      ${(route.page==="home" || route.page==="diagnostics") && browserPanel()}
      ${content()}
    </main></div><div class="busy-line" aria-hidden="true"></div>`);
  transfers.draw();
  if (checking) recovery.showAge();
  if (detail && route.page==="detail") connectTraining(detail);
  const form=document.getElementById("experiment");
  if (form instanceof HTMLFormElement) {
    fileSelection(form);
    referenceSelection(form);
    paintCheck();
  }
  const log=document.getElementById("log-text");
  if (log) log.scrollTop=log.scrollHeight;
}

async function refreshTransfer() {
  const box=document.getElementById("log-text");
  const input=document.activeElement;
  const selection=input instanceof HTMLInputElement && input.id==="log-query" ?
    [input.selectionStart,input.selectionEnd] : null;
  const scroll=box && box.scrollHeight-box.clientHeight-box.scrollTop>20 ? box.scrollTop:null;
  const focusStop=input instanceof HTMLButtonElement && input.dataset.action==="stop-transfer";
  await load();
  const latest=document.getElementById("log-text");
  if (scroll!=null && latest) latest.scrollTop=scroll;
  const field=document.getElementById("log-query");
  if (selection && field instanceof HTMLInputElement) {
    field.focus({preventScroll:true});
    field.setSelectionRange(selection[0],selection[1]);
  }
  if (focusStop) {
    const stop=shell.querySelector('[data-action="stop-transfer"]');
    if (stop instanceof HTMLButtonElement) stop.focus({preventScroll:true});
  }
}

// Only the local controller sets deadlines. No SSH, review or implicit retry on expiry.
/** @param {Dashboard} index */
function applyIndex(index) {
  data=index;
  clearTimeout(clock);
  due=false;
  if (plan) {
    const current=plan.id;
    plan=index.plans.find(p=>p.id===current) ||
      (index.focused_plan?.id===current?index.focused_plan:null);
  }
  if (index.next_change) {
    clock=window.setTimeout(()=>{
      due=true;
      if (connected && !busy && document.visibilityState==="visible") void task(age);
    },Math.max(100,Date.parse(index.next_change)-Date.now()+50));
  }
}

function updatePreview() {
  byId("as-of").textContent="台账读取于 "+stamp(data.at,true).slice(11);
  for (const badge of shell.querySelectorAll("[data-state]")) {
    const row=data.nodes.find(n=>n.key===badge.getAttribute("data-state"));
    mount(badge,status(row?.state || "UNKNOWN"));
  }
  const box=document.getElementById("preview");
  if (box) mount(box,preview(data,plan));
}

async function age() {
  due=false;
  if (savedPage(route.page) || route.page==="recovery" || route.page==="matrix") return;
  if (route.page==="agent" && messages) {
    applyIndex(await readIndex());
    await refreshMailbox(messages.page);
    return;
  }
  if (route.page==="new") {
    // Preserve incomplete arguments, checkbox selections, focus and in-progress edits.
    const previous=plan;
    applyIndex(await readIndex());
    updatePreview();
    if (previous && !plan) notice("计划有效期已结束，请重新预览");
    return;
  }
  if (route.page==="detail" && route.pane==="logs") {
    await refreshTransfer();
    return;
  }
  const outputs=[...shell.querySelectorAll('input[name="outputs"]:checked')].map(e=>e.getAttribute("value"));
  const opened=[...shell.querySelectorAll("details")].map(d=>d.open);
  const input=document.activeElement;
  const filterEdit=input instanceof HTMLInputElement && input.name==="query"?
    [input.selectionStart,input.selectionEnd]:null;
  const scrollY=window.scrollY;
  await load();
  [...shell.querySelectorAll("details")].forEach((d,i)=>{ d.open=opened[i] ?? d.open; });
  for (const field of shell.querySelectorAll('input[name="outputs"]:enabled')) {
    if (field instanceof HTMLInputElement && outputs.includes(field.value)) field.checked=true;
  }
  const query=shell.querySelector("input[name=query]");
  if (filterEdit && query instanceof HTMLInputElement) {
    query.focus({preventScroll:true});
    query.setSelectionRange(filterEdit[0],filterEdit[1]);
  }
  window.scrollTo(0,scrollY);
}

/** @returns {NavState} */
function currentRoute() {
  const [key,id="",panel="overview"]=location.hash.slice(1).split("/");
  const page=/** @type {Page} */ (Object.hasOwn(titles,key)?key:"home");
  const pane=/** @type {PaneName} */ (["overview","training","history","outputs","logs"].includes(panel)?panel:"overview");
  if ((page==="recovery" || page==="matrix" || page==="saved-report") && location.hash!=="#"+page)
    return {page,key:location.hash.slice(page.length+2)||"/",pane};
  return {page,key:id,pane};
}

/** @param {string} run */
function readDetail(run) {
  return call("detail",{run,metric:sources.get(run)});
}

/** @param {string[]} runs @param {Map<string,string>} choices */
async function compare(runs,choices) {
  const items=runs.map(run=>({run,metric:choices.get(run) || null}));
  return items.length>=2 ? call("compare",{items}) : null;
}

function updateTray() {
  mount(byId("selection"),tray(data,selected));
  const btn=shell.querySelector('button[data-action="compare"]');
  if (btn instanceof HTMLButtonElement) {
    btn.disabled=selected.length<2;
    mount(btn,html`${icon("compare")}对比已选 (${selected.length})`);
  }
}

function checkedTasks() {
  return [...shell.querySelectorAll('input[name="task-file"]:checked')].map(el=>el.getAttribute("value"));
}

function updateBatch() {
  const size=checkedTasks().length;
  const count=document.getElementById("task-count");
  if (count) count.textContent="已选 "+size+" / 3";
  const submit=shell.querySelector('[data-action="task-batch"]');
  if (submit instanceof HTMLButtonElement) submit.disabled=size<1 || size>3;
  for (const box of shell.querySelectorAll('input[name="task-file"]')) {
    if (box instanceof HTMLInputElement) box.disabled=!box.checked && size>=3;
  }
}

/** @param {Dashboard} index @param {string|null} project @param {string|null} run */
function fileScopeExists(index,project,run) {
  return (!project || index.project_groups.some(g=>g.project_scope===project)) &&
    (!run || index.runs.some(r=>r.run===run && (!project || r.project_scope===project)));
}

/** @param {string|null} project @param {string|null} run @param {string} focus */
function scopeFiles(project,run,focus) {
  transfers.stop();
  if (!fileScopeExists(data,project,run)) { render(); return; }
  fileProject=project;
  fileRun=run;
  if (busy) deferred=true;
  else void task(async()=>{
    try { await load(true); }
    catch (err) {
      files=null;
      render();
      throw err;
    }
    document.getElementById(focus)?.focus({preventScroll:true});
  });
}

/** @param {Dashboard} index @param {NavState} next @param {number} page */
async function readFiles(index,next,page) {
  if (!["sync","results"].includes(next.page)) return null;
  const project_scope=fileProject,run=fileRun;
  if (fileScopeExists(index,project_scope,run)) {
    try {
      const mode=scope(next.page,next.key);
      const result=await call("sync-list",{mode,page,run,project_scope});
      if (result.mode===mode && result.run===fileRun && result.project_scope===fileProject) return result;
    } catch (err) {
      if (!(err instanceof LocalError && err.code==="PROJECT_CHANGED")) throw err;
    }
  }
  transfers.stop();
  return null;
}

/** @param {boolean} [navigate] @param {string} [action] @param {string} [value] */
async function load(navigate=false,action="",value="") {
  const next=currentRoute();
  if (savedPage(next.page)) {
    clearTimeout(clock);
    due=false;
    recovery.stop();
    transfers.stop();
    pendingSources.clear();
    const current=()=>connected && !deferred && currentRoute().page===next.page && currentRoute().key===next.key;
    await saved.read(next.page==="saved-report"?next.key:null,action,value,current);
    if (!current()) return;
    route=next;
    render();
    saved.focus(action);
    return;
  }
  if (next.page==="recovery") {
    clearTimeout(clock);
    due=false;
    transfers.stop();
    pendingSources.clear();
    await recovery.read(next.key,action,value);
    if (currentRoute().page!=="recovery" || currentRoute().key!==next.key) return;
    route=next;
    render();
    if (navigate) window.scrollTo(0,0);
    byId("main").focus({preventScroll:true});
    return;
  }
  recovery.stop();
  const previous=files;
  const picks=!navigate && next.page==="sync" ? checkedTasks() : [];
  const index=await readIndex(next.page==="matrix"?matrix.focus(next.key):undefined);
  if (next.page==="matrix") {
    await matrix.read(next.key,index);
    if (currentRoute().page!=="matrix" || currentRoute().key!==next.key) return;
  }
  if (next.page==="queue" && next.key!=="drafts") queueQuery.page=index.queue_page.page;
  const browse=["runs","queue"].includes(next.page) && next.key==="drafts";
  files=await readFiles(index,next,navigate?0:(files?.page || 0));
  messages=next.page==="agent"?await call("agent-inbox",{page:navigate?0:(messages?.page || 0)}):null;
  if (messages?.next_change && (!index.next_change || messages.next_change<index.next_change)) {
    index.next_change=messages.next_change;
  }
  if (!browse || navigate) cursors=[null];
  archive=browse?await call("drafts",{before:cursors.at(-1) || null}):null;
  if (archive?.next_change && (!index.next_change || archive.next_change<index.next_change)) {
    index.next_change=archive.next_change;
  }
  if (next.page==="runs" && navigate && route.key!==next.key && next.key) filter=filters(next.key);
  if (next.page==="detail") {
    if (next.key!==detail?.run) { query=""; stream="stdout"; }
    const item=await readDetail(next.key);
    if (item.run!==detail?.run || detail.logs[stream].anchor!==item.logs[stream].anchor) pages.reset();
    detail=item;
  }
  if (next.page==="compare") {
    comparisons=await compare(selected,sources);
  }
  applyIndex(index);
  route=next;
  const form=!navigate && next.page==="matrix"?document.getElementById("matrix-form"):null;
  const fields=form instanceof HTMLFormElement?new FormData(form):null;
  render();
  if (fields) for (const control of shell.querySelectorAll("#matrix-form select,#matrix-form textarea")) {
    if (control instanceof HTMLSelectElement || control instanceof HTMLTextAreaElement)
      control.value=String(fields.get(control.name));
  }
  if (picks.length && files && previous && files.run===previous.run && files.project_scope===previous.project_scope &&
      files.mode===previous.mode && files.page===previous.page) {
    for (const field of shell.querySelectorAll('input[name="task-file"]')) {
      if (field instanceof HTMLInputElement && picks.includes(field.value)) field.checked=true;
    }
    updateBatch();
  }
  if (navigate) {
    window.scrollTo(0,0);
    byId("main").focus({preventScroll:true});
  }
}

/** @param {string} fragment */
function go(fragment) {
  if (location.hash==="#"+fragment) render();
  else location.hash=fragment;
}

/** @param {string} code */
function locked(code) {
  connected=false;
  saved.leave();
  recovery.stop();
  diagnosing=false;
  clearTimeout(clock);
  transfers.stop();
  document.body.classList.remove("menu-open");
  mount(shell,html`<div class="welcome">
    <img src="/mark.svg" width="40" height="40" alt="">
    <h1>LabMoor</h1><p role="alert">${code==="SESSION_REQUIRED"?"当前页签没有有效会话。":explain(code)}</p>
    ${returnHelp()}
    <p>如果使用默认启动方式并已记住浏览器，保留原终端，再次双击原启动器即可请求打开原网址。</p>
    <p>原终端有提示时，输入 <kbd>O</kbd> 并回车返回已记住的浏览器。要重新配对，等当前操作结束后输入 <kbd>R</kbd> 并回车。
      若服务已关闭，请把 PRIVATE_CONTROLLER 替换为原控制端根，重新启动工作台。</p>
    <code>labmoor --home PRIVATE_CONTROLLER workbench</code>
    <p class="micro">请在 3 分钟内打开新配对页。远端实验仍按原时限运行。未确认的操作请先核对原 Run，勿重复提交。</p>
  </div>`);
}

/** @param {string} code */
function localOnly(code) {
  connected=false;
  saved.leave();
  recovery.stop();
  diagnosing=true;
  deferred=false;
  pendingSources.clear();
  plan=null;
  clearTimeout(clock);
  transfers.stop();
  document.body.classList.remove("menu-open");
  mount(shell,html`<main id="main" class="local-review panel" tabindex="-1">
    <img src="/mark.svg" width="36" height="36" alt="LabMoor">
    <h1>无法读取工作台记录</h1>
    <p role="alert">${explain(code)} <code>${code}</code></p>
    <p>当前页面已暂停远端操作。请先核验本机记录，不要重新初始化或重复提交。</p>
    <div class="actions">${button("diagnose","本机自检","shield","primary")}
      ${button("recover-local","预留核对","list")}
      ${button("reports-local","已保存报告","chart")}
      ${button("retry-local","重新读取总览","refresh")}</div>
    <details><summary>如何保留原实验</summary>
      <p>保留原控制端目录、台账和存档。短暂占用解除后可重新读取。
        发现证据冲突时，先离线核查。没有显示的作业仍可能运行。</p>
      <code class="code-block">labmoor --home PRIVATE_CONTROLLER research verify --json</code>
      <p>已知原 Run 时，可加上 <code>--run RUN_ID</code> 单独核验该记录。</p>
    </details></main>`);
  byId("main").focus();
}

/** @param {string} code */
function sessionExpired(code) {
  return ["SESSION_REQUIRED","PAIRING_DENIED","PAIRING_EXPIRED","BROWSER_CHANGED","BROWSER_STORAGE"].includes(code);
}

/** @param {string|undefined} [focus] */
async function readIndex(focus=plan?.id) {
  const nav=currentRoute();
  const queue=nav.page==="queue" && nav.key!=="drafts"?queueQuery:undefined;
  try {
    const index=await call("index",{queue,focus});
    if (!index?.counts || !index.queue || !index.sync || !index.compatibility || !Array.isArray(index.runs))
      throw new LocalError("LOCAL_ERROR");
    return index;
  } catch (err) {
    const code=err instanceof LocalError?err.code:"LOCAL_ERROR";
    if (sessionExpired(code)) locked(code);
    else localOnly(code);
    throw err;
  }
}

/** @param {string} [page] */
async function reopenIndex(page="home") {
  history.replaceState(null,"","#"+page);
  diagnosing=false;
  connected=true;
  await load(true);
}

/** @param {()=>Promise<void>} fn */
async function task(fn) {
  if (busy) return;
  busy=true;
  document.body.classList.add("busy");
  shell.setAttribute("aria-busy","true");
  try { await fn(); }
  catch (err) {
    const code=err instanceof LocalError?err.code:"LOCAL_ERROR";
    if (sessionExpired(code) || (!connected && !diagnosing)) locked(code);
    else if (diagnosing || !data || ["PLAN_CORRUPT","PLAN_HISTORY","RESERVATION_HISTORY","STATE_HISTORY",
      "CLOSURE_HISTORY","LEDGER_CONFLICT"].includes(code)) localOnly(code);
    else await failure(code);
  } finally {
    busy=false;
    shell.removeAttribute("aria-busy");
    document.body.classList.remove("busy");
    if (deferred && connected) {
      deferred=false;
      pendingSources.clear();
      void task(()=>load(true));
    } else if (pendingSources.size && connected) {
      void task(applySources);
    } else if (due && connected && document.visibilityState==="visible") {
      void task(age);
    }
  }
}

async function applySources() {
  const choices=new Map(pendingSources);
  pendingSources.clear();
  try {
    if (route.page==="compare") {
      for (const key of choices.keys()) if (!selected.includes(key)) choices.delete(key);
      comparisons=await compare(selected,new Map([...sources,...choices]));
    } else if (route.page==="detail" && detail && choices.has(detail.run)) {
      const run=detail.run;
      detail=await call("detail",{run,metric:choices.get(run)});
    } else return;
    for (const [run,source] of choices) sources.set(run,source);
  } finally {
    // On rejection restore the last source that has actual matching data.
    render();
  }
}

function capture() {
  const form=document.getElementById("experiment");
  if (form instanceof HTMLFormElement) draft=readForm(form);
}

function viewingFiles() {
  const now=currentRoute();
  if (deferred || !connected || now.page!==route.page || now.key!==route.key || now.pane!==route.pane) return false;
  if (now.page==="detail") return now.pane==="outputs" && detail?.run===now.key;
  return !!files && (now.page==="sync" || now.page==="results") && files.mode===scope(now.page,now.key) &&
    files.run===fileRun && files.project_scope===fileProject;
}

function viewingMatrix() {
  const now=currentRoute();
  return connected && !deferred && route.page==="matrix" && now.page===route.page && now.key===route.key;
}

/** @param {string} id */
async function saveMatrix(id) {
  if (!viewingMatrix()) return;
  const reviewed=await matrix.review(id);
  if (!reviewed || !viewingMatrix()) return;
  // A reload after dispatch can only retrieve the original receipt by its digest.
  history.replaceState(null,"","#matrix/"+id);
  route=currentRoute();
  matrix.pending(id);
  render();
  window.scrollTo(0,0);
  if (await matrix.save(reviewed) && viewingMatrix()) applyIndex(await readIndex());
  if (viewingMatrix()) {
    render();
    byId("main").focus({preventScroll:true});
  }
}

/** @param {string} key */
function selectedObject(key) {
  if (!viewingFiles()) throw new LocalError("SYNC_CHANGED");
  const item=files?.items.find(i=>i.key===key);
  const owner=route.page==="detail"?detail:item;
  const file=route.page==="detail"?detail?.files.find(i=>i.key===key):item;
  if (!owner || !file || file.kind==="log" || !/^[0-9a-f]{64}$/.test(key)) throw new LocalError("SYNC_CHANGED");
  return {run:owner.run,attempt:owner.attempt,file};
}

/** @param {"object-health"|"download-finalize"|"download-check"} action @param {string} key */
async function localObject(action,key) {
  const selected=selectedObject(key);
  const {run,file}=selected;
  if (action==="download-finalize" && !file.can_finalize || action==="download-check" && !file.can_check)
    throw new LocalError("SYNC_UNAVAILABLE");
  if (action!=="download-check" && !await checkObject(selected,action==="download-finalize")) return;
  if (!viewingFiles()) return;
  if (action==="object-health") {
    const status=byId("object-checking");
    status.textContent="正在核对选中对象的本机分段、发布副本与生成端声明。未连接远端。";
    status.scrollIntoView({block:"nearest"});
    try {
      const result=await call(action,{run,key});
      status.replaceChildren();
      if (viewingFiles()) await objectReport(selected,result);
    } finally {
      status.replaceChildren();
    }
    return;
  }
  const local=await call(action,{run,key});
  if (local.run!==run || local.key!==key) throw new LocalError("OBJECT_CHANGED");
  if (!viewingFiles()) return;
  await load();
  if (!deferred) await localDownload(local);
}

/** Never carry a previous suggestion into a new scope, run or transfer window.
 * @param {SyncPage} displayed @param {string} run */
async function recommended(displayed,run) {
  if (transfers.current) { notice("请先停止当前读取，再核对下一批。"); return; }
  if (!viewingFiles() || batch(displayed)?.run!==run) throw new LocalError("SYNC_CHANGED");
  const latest=await readFiles(data,route,0);
  if (!viewingFiles()) return;
  const r=latest && batch(latest);
  if (!latest || !r || !sameBatch(displayed,latest)) {
    await load();
    if (!deferred) await open("建议已变化",html`<p>已重新读取本机台账。请核对当前范围，再决定下一步。</p>`);
    return;
  }
  const key=latest.items[0].key;
  if (r.action==="finalize") return localObject("download-finalize",key);
  const params=r.action==="collect"?{run,names:latest.items.map(i=>i.name)}:{run,key};
  const decision=await call("review",{operation:r.action,params});
  if (!viewingFiles()) return;
  if (!matchesReview(latest,decision)) throw new LocalError("SYNC_CHANGED");
  await reviewed(decision,viewingFiles);
}

/** @param {RemoteOp} operation @param {RequestArgs} params */
async function remote(operation,params) {
  capture();
  transfers.stop();
  const scoped=(route.page==="sync" || route.page==="results" || route.page==="detail" && route.pane==="outputs") &&
    ["collect","download","sync"].includes(operation);
  if (scoped && !viewingFiles()) return;
  const decision=await call("review",{operation,params});
  await reviewed(decision,scoped?viewingFiles:undefined);
}

/** @param {Review} decision @param {() => boolean} [present] */
async function reviewed(decision,present=()=>true) {
  const operation=decision.operation;
  if (operation==="launch" && (!decision.manifest || !decision.plan ||
      decision.manifest.current.confirm!==decision.plan.confirm ||
      decision.manifest.current.snapshot!==decision.plan.snapshot)) throw new LocalError("SOURCE_MISMATCH");
  if (!present() || !await authorize(data,decision) || !present()) return;
  let response;
  try {
    response=await call("approve",{id:decision.id,digest:decision.digest});
  } catch (err) {
    if (operation==="launch") plan=null;
    try { await load(); } catch { /* preserve the first failure */ }
    await failure(err instanceof LocalError?err.code:"LOCAL_ERROR",true);
    return;
  }
  if (operation==="launch" && response.run) {
    plan=null;
    draft=null;
    inputReview=null;
    base=null;
    go("detail/"+response.run);
    notice("已保存原始 Run，请核对实际启动状态。");
    return;
  }
  if (response.window) {
    transfers.start(response.window);
    return;
  }
  if (operation==="refresh" || operation==="observe") plan=null;
  await load();
  notice(({refresh:"节点与环境观测已更新",observe:"硬件观测已更新",
    measure:"已核对受管目录和历史回执，留存统计已更新",
    sync:"读取完成，可查看最新校验进度",status:"已核对原 Attempt",cancel:"已提交取消请求，请核对退出证据",
    "route-status":"已从所选路线核对原实验，本次未重新提交",
    launch:"实验记录已更新",follow:"跟踪已结束",collect:"读取已结束",download:"取回已结束"})[operation]);
}

/** @param {boolean} candidates */
async function observeSet(candidates) {
  capture();
  const selection=await selectNodes(data,candidates?(draft?.hosts || []):null);
  if (!selection) return;
  const decision=await call("review-nodes",selection);
  if (!await reviewNodes(data,decision)) return;
  transfers.stop();
  invalidate();
  let result;
  try {
    result=await call("approve-nodes",{id:decision.id,digest:decision.digest});
  } catch (err) {
    try { await load(); } catch { /* preserve the first failure */ }
    await failure(err instanceof LocalError?err.code:"LOCAL_ERROR",true);
    return;
  }
  await load();
  await observedNodes(data,result);
}

function paintCheck() {
  const panel=document.getElementById("input-check");
  if (!panel) return;
  panel.hidden=!inputReview;
  if (inputReview) mount(panel,checkedInputs(data,inputReview));
  else panel.replaceChildren();
}

/** @param {HTMLFormElement} form */
async function inspectForm(form) {
  if (!form.reportValidity()) return;
  const settings=readForm(form,true,true);
  const baseline=base?{...base.source,mode:base.mode}:undefined;
  const request=revision;
  const result=await call("check-settings",{settings,baseline});
  if (request!==revision || !form.isConnected || currentRoute().page!=="new") {
    notice("核对期间表单有更改，请重新检查");
    return;
  }
  if (plan && (!result.valid || plan.snapshot!==result.snapshot)) {
    plan=null;
    updatePreview();
  }
  inputReview=result;
  paintCheck();
  const panel=byId("input-check");
  panel.focus({preventScroll:true});
  panel.scrollIntoView({block:"center"});
}

function invalidate() {
  revision++;
  if (inputReview) { inputReview=null; paintCheck(); }
  if (!plan) return;
  plan=null;
  const box=document.getElementById("preview");
  if (box) mount(box,preview(data,null));
}

/** @param {Settings} settings @param {SourceRef|null} source @param {Plan|null} [previewPlan]
 * @param {string} [template] */
function useDraft(settings,source,previewPlan=null,template="") {
  inputReview=null;
  draft=structuredClone(settings);
  base=source?selection(source,settings,template):null;
  plan=previewPlan;
  revision++;
  go("new");
}

/** @param {string} key */
async function saveRecipe(key) {
  const source=detail?.run===key && route.page==="detail" ? detail.source :
    plan?.id===key ? {plan:plan.id,confirm:plan.confirm,snapshot:plan.snapshot,
      mode:plan.local_source?.mode || plan.baseline?.source.mode || "current"} : null;
  if (!source) throw new LocalError("REVIEW_REQUIRED");
  const name=await recipeName(source);
  if (!name) return;
  await call("save-template",{...name,plan:source.plan,confirm:source.confirm});
  await load();
  notice("已保存到本机，可在项目页管理模板");
}

/** @param {string} key @param {boolean} toggle */
async function chooseRecipe(key,toggle) {
  const id=key || /** @type {HTMLSelectElement} */ (byId("recipe")).value;
  const row=data.templates.find(t=>t.id===id);
  if (!row) throw new LocalError("UNKNOWN_TEMPLATE");
  const stamp=row.stamp;
  if (toggle) {
    await call("template-state",{id,stamp,archived:!row.archived});
    await load();
    notice(row.archived?"已恢复模板":"已归档，仍可恢复");
  } else {
    const recipe=await call("template",{id,stamp});
    useDraft(recipe.settings,recipe.source,null,row.label);
    notice("模板已载入，核对配置后重新预览");
  }
}

/** @param {number} page */
async function refreshMailbox(page) {
  const updated=await call("agent-inbox",{page});
  if (route.page!=="agent" || !messages) return;
  messages=updated;
  if (updated.next_change && (!data.next_change || updated.next_change<data.next_change)) {
    applyIndex({...data,next_change:updated.next_change});
  }
  mount(byId("mailbox"),mailbox(data,updated));
}

/** @param {string} action @param {string} value */
async function agentAction(action,value) {
  if (!messages || route.page!=="agent") return;
  if (action==="agent-refresh" || action==="agent-page") {
    await refreshMailbox(action==="agent-page"?Number(value):messages.page);
    return;
  }
  if (action==="agent-close-study" || action==="agent-compare-study") {
    const card=messages.studies.rows.find(row=>row.handle===value);
    if (!card) throw new LocalError("UNKNOWN_SHARE");
    if (action==="agent-close-study") {
      if (!await closeStudy(card)) return;
      await call(action,{handle:value});
      await refreshMailbox(messages.page);
      notice("试验授权已撤销，正在运行的实验仍需单独核对");
    } else {
      const runs=card.items.flatMap(item=>item.run && item.score!==null?[item.run]:[]);
      if (runs.length<2 || runs.length>4) throw new LocalError("REVIEW_REQUIRED");
      selected=runs;
      for (const run of runs) sources.delete(run);
      go("compare");
    }
    return;
  }
  const [share,index]=value.split("/");
  const number=Number(index);
  const origin={share,number};
  if (!messages.items.some(item=>item.share===share)) throw new LocalError("UNKNOWN_SHARE");
  if (action==="agent-draft") {
    const candidate=await call(action,origin);
    if (!candidate.settings || !candidate.local_source) throw new LocalError("PRIVATE_INPUT");
    useDraft(candidate.settings,candidate.local_source,candidate);
    notice("已载入冻结源码草稿。提交前需重新规划并审核");
  } else if (action==="agent-review") {
    transfers.stop();
    const decision=await call(action,origin);
    if (decision.agent?.share!==share || decision.agent.number!==number ||
        !["status","sync"].includes(decision.operation)) throw new LocalError("REVIEW_REQUIRED");
    await reviewed(decision);
  } else if (action==="agent-revoke" || action==="agent-decline") {
    const revoke=action==="agent-revoke";
    if (!await closeSharing(share,revoke?0:number)) return;
    if (revoke) await call("agent-revoke",{share});
    else await call("agent-decline",origin);
    await refreshMailbox(messages.page);
    notice(revoke?"共享已撤销":"已拒绝此项请求");
  }
}

/** @param {string} action @param {string} value */
async function press(action,value) {
  if (action==="argument-review") return matrix.inspect(viewingMatrix);
  if (action==="argument-apply" && viewingMatrix()) return matrix.apply(value);
  if (action==="matrix-save") return saveMatrix(value);
  if (route.page==="matrix" && action==="zone") {
    toggleZone();
    for (const el of shell.querySelectorAll('[data-action="zone"]')) el.textContent=zone();
    return;
  }
  if (action==="browser-session") return manageBrowser();
  if (action==="browser-copy") return copyReturnURL();
  if (savedPage(route.page) && action!=="theme" && action!=="help") {
    const current=currentRoute();
    if (deferred || current.page!==route.page || current.key!==route.key) return;
    if (action==="zone") {
      toggleZone();
      for (const el of shell.querySelectorAll("time")) el.textContent=stamp(el.dateTime,true);
      for (const el of shell.querySelectorAll('[data-saved-zone],[data-action="zone"]')) el.textContent=zone();
    } else if (action==="saved-back") {
      byId("saved-graph").focus();
    } else if (action==="reload" || action.startsWith("saved-")) await load(false,action,value);
    return;
  }
  if (route.page==="recovery" && action!=="theme" && action!=="help") {
    const current=currentRoute();
    if (current.page!==route.page || current.key!==route.key) return;
    if (action==="zone") {
      toggleZone();
      for (const el of shell.querySelectorAll("time")) el.textContent=stamp(el.dateTime,true);
      for (const el of shell.querySelectorAll('[data-recovery-zone],[data-action="zone"]')) el.textContent=zone();
    } else if (action==="reload" || action.startsWith("recovery-")) {
      if (action==="recovery-first") history.replaceState(null,"","#recovery");
      await load(true,action,value);
    }
    return;
  }
  if (action.startsWith("agent-")) return agentAction(action,value);
  if (files && (action.startsWith("task-") || action.startsWith("download")) &&
      action!=="task-clear" && (files.run!==fileRun || files.project_scope!==fileProject))
    throw new LocalError("SYNC_CHANGED");
  if (action==="theme") {
    const root=document.documentElement;
    root.dataset.theme=root.dataset.theme==="dark"?"light":"dark";
    for (const b of shell.querySelectorAll('[data-action="theme"]')) {
      b.textContent=root.dataset.theme==="dark"?"浅色":"深色";
    }
    return;
  }
  if (action==="reload" || action==="zone") {
    capture();
    if (action==="zone") toggleZone();
    await load();
    if (action==="reload") notice("已读取本机台账，未发起 SSH");
  } else if (action==="edit-arguments" || action==="inspect-form" || action==="field") {
    const form=byId("experiment");
    if (!(form instanceof HTMLFormElement)) return;
    if (action==="field") goToField(form,value);
    if (action==="inspect-form") await inspectForm(form);
    if (action==="edit-arguments") {
      const field=form.elements.namedItem("argv");
      if (field instanceof HTMLTextAreaElement) await editArguments(field);
    }
  } else if (action==="save-draft") {
    const form=byId("experiment");
    if (form instanceof HTMLFormElement && form.reportValidity()) await prepare(form,true);
  } else if (action==="help") await help(value);
  else if (["project-runs","project-sync","project-results"].includes(action)) {
    if (!value || !data.project_groups.some(g=>g.project_scope===value && g.runs))
      throw new LocalError("PROJECT_CHANGED");
    if (action==="project-runs") {
      filter={...filters(),project:value};
      go("runs");
    } else {
      transfers.stop();
      fileProject=value;
      fileRun=null;
      go(action==="project-sync"?"sync":"results");
    }
  }
  else if (action==="task-run" && detail && detail.run===value) {
    transfers.stop();
    fileProject=detail.project_scope;
    fileRun=detail.run;
    go("sync/all");
  }
  else if (action==="task-clear") {
    transfers.stop();
    fileProject=null;
    fileRun=null;
    await load(true);
    document.getElementById("file-run")?.focus({preventScroll:true});
  }
  else if (action==="task-recommend" && files) await recommended(files,value);
  else if (action==="task-batch" && files) {
    const keys=checkedTasks();
    const chosen=files.items.filter(f=>f.run===value && f.can_collect && keys.includes(f.key));
    if (route.page!=="sync" || !value || fileRun!==value || files.run!==value ||
        !keys.length || keys.length>3 || chosen.length!==keys.length) throw new LocalError("SYNC_CHANGED");
    await remote("collect",{run:value,names:chosen.map(f=>f.name)});
  }
  else if (action==="task-page" && files) {
    transfers.stop();
    files=await readFiles(data,route,Number(value));
    render();
    shell.querySelector(".library")?.scrollIntoView({block:"start"});
  }
  else if (action==="download") {
    const {file,run}=selectedObject(value);
    if (!file.can_download) throw new LocalError("SYNC_UNAVAILABLE");
    await remote("download",{run,key:file.key});
  }
  else if (action==="download-check" || action==="download-finalize" || action==="object-health") {
    if (transfers.current) { notice("请先停止当前读取，再核对本机副本。"); return; }
    await localObject(action,value);
  }
  else if ((action==="task-read" || action==="task-save") && files) {
    const item=files.items.find(f=>f.key===value);
    if (!item) throw new LocalError("SYNC_CHANGED");
    if (action==="task-read") {
      if (!item.can_read) throw new LocalError("SYNC_UNAVAILABLE");
      await remote(item.can_collect?"collect":"sync",{run:item.run,names:[item.name]});
    } else {
      await call("sync-intent",{run:item.run,key:item.key,stamp:item.stamp,saved:!item.saved});
      await load();
      notice(item.saved?"已移出本机待办":"已加入本机待办，未授权网络操作");
    }
  }
  else if (action==="clear-resources") {
    Object.assign(resourceFilter,{query:"",kind:"",node:""});
    render();
  }
  else if (action==="describe-resource" || action==="resource-draft") {
    const item=data.resources.find(row=>row.key===value);
    if (!item) throw new LocalError("REVIEW_REQUIRED");
    if (action==="describe-resource") {
      const values=await resourceDialog(item);
      if (!values) return;
      await call(action,{key:item.key,stamp:item.stamp,confirm:item.confirm,...values});
      await load();
      notice("已保存本机标注，远端未变更");
    } else {
      if (item.role==="directory" || !data.projects.length || item.comparison==="CHANGED")
        throw new LocalError("REVIEW_REQUIRED");
      if (draft && !await useResourceDialog(item)) return;
      const settings=initial(data);
      settings.hosts=[item.host];
      if (item.role==="environment") settings.environment=item.name;
      else settings.references=[{name:item.name,kind:item.role}];
      useDraft(settings,null);
      notice("已预填本机表单，请核对项目、节点与依赖");
    }
  }
  else if (action==="organize" && detail) {
    const d=detail;
    const values=await organizeDialog(d);
    if (!values) return;
    await call("organize",{kind:"run",item:d.run,confirm:d.submission,stamp:d.organization.stamp,values});
    await load();
    notice("已保存本机整理信息");
  }
  else if (action==="priority") {
    const candidate=(archive?.plans || data.plans).find(row=>row.id===value);
    if (!candidate) throw new LocalError("REVIEW_REQUIRED");
    const priority=await priorityDialog(candidate);
    if (priority===null) return;
    await call("organize",{kind:"plan",item:candidate.id,confirm:candidate.confirm,
      stamp:candidate.organization.stamp,values:{priority}});
    await load();
    notice("已调整人工审阅顺序");
  }
  else if (action==="retry-draft" && detail?.can_retry) {
    const d=detail;
    if (!await retryDialog(d)) return;
    const next=await call("retry-draft",{run:d.run,attempt:d.attempt,confirm:d.submission});
    if (!next.settings || !next.local_source) throw new LocalError("PRIVATE_INPUT");
    useDraft(next.settings,next.local_source,next);
    notice("已保存独立的重试草稿，尚未提交");
  }
  else if (action==="verify") {
    const report=await call("verify",value?{run:value}:{});
    await verification(data,report);
  }
  else if (action==="check-registration" || action==="decline-registration") {
    const row=data.imports.find(item=>item.id===value);
    if (!row) throw new LocalError("REGISTRATION_CHANGED");
    const save=action==="check-registration";
    if (!await reviewRegistration(data,row,save)) return;
    const result=await call("registration",{id:row.id,stamp:row.stamp,decision:save?"save":"dismiss"});
    await load();
    notice(result.saved?"本机关联已保存":"已撤回申请，原关联不变");
  }
  else if (action==="location" && detail) {
    const d=detail;
    const file=d.files.find(f=>f.can_locate && f.name===value);
    if (!file?.identity || file.bytes==null) throw new LocalError("CHECKPOINT_CHANGED");
    const args={run:d.run,attempt:d.attempt,submission:d.submission,name:file.name,
      identity:file.identity,bytes:file.bytes};
    if (!await reviewLocation(data,d,file)) return;
    const result=await call("locate",args);
    await savedLocation(result.record,result.digest);
  }
  else if (action==="new-project" || action==="clear-form") {
    useDraft(initial(data,value),null);
  } else if (action==="duplicate" && detail?.settings) {
    useDraft(detail.settings,detail.source);
  } else if (action==="save-template") await saveRecipe(value);
  else if (action==="use-template" || action==="template-state") {
    await chooseRecipe(value,action==="template-state");
  } else if (action==="variants" && plan?.id===value) {
    const values=await variantValues(plan);
    if (!values) return;
    const group=await call("variants",{plan:value,confirm:plan.confirm,...values});
    go("runs/plans");
    notice("已生成 "+group.plans.length+" 份独立预览，尚未提交");
  } else if (action==="queue-reset" || action==="queue-next" || action==="queue-prev") {
    if (action==="queue-reset") queueQuery={scope:"active",page:0,priority:null,project:null};
    else queueQuery.page=Math.min(data.queue_page.last,Math.max(0,queueQuery.page+(action==="queue-next"?1:-1)));
    await load();
    shell.querySelector("#queue-scope")?.closest("select")?.focus();
  } else if (action==="draft-next" || action==="draft-prev") {
    if (action==="draft-next" && archive?.before) cursors.push(archive.before);
    if (action==="draft-prev" && cursors.length>1) cursors.pop();
    await load();
    shell.querySelector(".queue")?.scrollIntoView({block:"start"});
  } else if (action==="load-plan" || action==="replan" || action==="withdraw") {
    const member=route.page==="matrix";
    if (member && !viewingMatrix()) return;
    const candidate=member?matrix.candidate(await readIndex(value),route.key,value):
      (archive?.plans || data.plans).find(row=>row.id===value);
    if (member && !viewingMatrix()) return;
    if (member && !candidate) {
      matrix.block("MATRIX_MEMBER");
      render();
      byId("main").focus();
      return;
    }
    if (!candidate) throw new LocalError("REVIEW_REQUIRED");
    if (action==="load-plan") {
      if (!candidate.settings) throw new LocalError("PRIVATE_INPUT");
      if (member) matrixOrigin={id:route.key,member:value};
      useDraft(candidate.settings,candidate.local_source || candidate.baseline?.source || null,candidate.expired?null:candidate);
      return;
    }
    if (!await editDraft(data,candidate,action==="withdraw")) return;
    if (member && !viewingMatrix()) return;
    const identity={plan:candidate.id,confirm:candidate.confirm};
    const result=await call(action,identity).catch(err=>{
      if (member && viewingMatrix()) {
        matrix.block("MATRIX_UNCERTAIN");
        render();
        byId("main").focus();
      }
      throw err;
    });
    if (member && !viewingMatrix()) return;
    if (action==="withdraw") {
      await load();
      notice("已移出计划，台账记录保留");
    } else {
      const updated=result.plan;
      if (!updated?.settings) throw new LocalError("PRIVATE_INPUT");
      if (member) matrixOrigin={id:route.key,member:updated.id};
      useDraft(updated.settings,updated.baseline?.source || null,updated);
      notice("已按本机观测重新评估，请核对新放置");
    }
  } else if (action==="working" || action==="working-selected") {
    const project=data.projects.find(row=>row.name===value);
    if (!project) throw new LocalError("PROJECT_CHANGED");
    const selected=action==="working-selected"
      ? Array.from(shell.querySelectorAll('input[name="files"]:checked'),el=>/** @type {HTMLInputElement} */ (el).value)
      : project.files;
    if (!selected.length) throw new LocalError("EMPTY_SELECTION");
    const against=data.project_groups.find(g=>g.project_scope===project.project_scope && g.current)?.latest || undefined;
    await snapshotDialog(await call("working",{project:value,key:project.key,files:selected,against}));
  } else if (action==="plan-files") {
    await snapshotDialog(await call("snapshot",{plan:value}));
  } else if (action==="run-files") {
    await snapshotDialog(await call("snapshot",{run:value}));
  } else if (action==="compare-files" && comparisons) {
    await snapshotDialog(await call("snapshot",{run:value,against:comparisons.experiments[0].run}));
  } else if (action==="launch") {
    const intent=plan?.id===value ? plan : (archive?.plans || data.plans).find(p=>p.id===value);
    if (!intent) throw new LocalError("APPROVAL_EXPIRED");
    await remote("launch",{plan:intent.id,confirm:intent.confirm});
  } else if (action==="observe-set") await observeSet(value==="candidates");
  else if (action==="refresh" || action==="observe" || action==="measure") await remote(action,{host:value});
  else if (action==="route-status" && detail) {
    if (!detail.routes?.some(r=>r.key===value)) throw new LocalError("ROUTE_UNAVAILABLE");
    await remote(action,{run:detail.run,route:value});
  }
  else if (action==="status" || action==="cancel") await remote(action,{run:value});
  else if (action==="compare") go("compare");
  else if (action==="baseline" && selected.includes(value)) {
    const order=[value,...selected.filter(run=>run!==value)];
    comparisons=await compare(order,sources);
    selected=order;
    render();
  } else if (action==="unpick" || action==="reset-picks") {
    selected=action==="unpick"?selected.filter(key=>key!==value):[];
    mount(byId("filtered"),filtered(data,filter,selected));
    updateTray();
  }
  else if (action==="clear-filters") { filter=filters(); render(); }
  else if (action==="stream" && (value==="stdout" || value==="stderr")) {
    pages.reset();
    stream=value;
    query="";
    render();
  } else if (detail && ["log-older","log-newer","log-latest","log-find"].includes(action)) {
    if (transfers.current) {
      transfers.stop();
      notice("正在浏览本机记录，已停止后续跟踪");
    }
    await pages.turn(action,detail,stream,query);
    render();
    byId("log-text").focus({preventScroll:true});
  } else if (action==="sample-page" && detail) {
    mount(byId("sample-rows"),sampleRows(detail,Number(value)));
    byId("sample-rows").scrollIntoView({block:"nearest"});
  } else if (action==="report") {
    const records=route.page==="compare"?comparisons?.experiments:
      route.page==="detail" && detail?.run===value?[detail]:null;
    if (!records) throw new LocalError("INVALID_REPORT");
    const items=records.map(d=>({run:d.run,metric:d.metrics?.source || null}));
    const review=await call("report",{items,confirm:null});
    if (review.experiments.some((e,i)=>e.source!==(records[i].metrics?.sha256 || null))) {
      throw new LocalError("REPORT_CHANGED");
    }
    if (!await reportDialog(review)) return;
    const saved=await call("report",{items,confirm:review.confirm});
    if (!await reportDialog(saved)) return;
    const event=await call("tensorboard",{report:saved.sha256,confirm:null});
    if (!event.files) { await eventDialog(event); return; }
    if (!await eventDialog(event)) return;
    await eventDialog(await call("tensorboard",{report:saved.sha256,confirm:event.confirm}));
  } else if (action==="export" && detail) {
    await call("export",{run:detail.run,name:value});
    await help("export",detail);
  } else if (detail && ["logs","sync-selected","sync-one","follow","collect"].includes(action)) {
    const names=action==="logs" || action==="follow" ? ["stdout","stderr"] : action==="sync-one" ? [value] :
      Array.from(document.querySelectorAll('input[name="outputs"]:checked'),
        e=>/** @type {HTMLInputElement} */ (e).value);
    if (!names.length || names.length>3) throw new LocalError("INVALID_READ");
    await remote(action==="follow" || action==="collect"?action:"sync",{
      run:detail.run,names,...(action==="follow" && followMinutes()!==3?{minutes:followMinutes()}:{})
    });
  }
}

function toggleMenu() {
  const shown=document.body.classList.toggle("menu-open");
  byId("menu-open").setAttribute("aria-expanded",String(shown));
}

document.addEventListener("click",event=>{
  if (!(event.target instanceof Element)) return;
  if (!busy && connected && route.page==="saved-report") {
    const ordinal=saved.inspect(event);
    if (ordinal!==null) {
      void task(()=>press("saved-point",String(ordinal)));
      return;
    }
  }
  const point=event.target.closest("[data-sample]");
  if (point && detail && route.page==="detail" && !busy) {
    inspectSample(detail,Number(point.getAttribute("data-sample")));
    return;
  }
  if (event.target.closest("a[href]")) {
    if (document.body.classList.contains("menu-open")) toggleMenu();
    return;
  }
  const target=event.target.closest("[data-action]");
  if (!(target instanceof HTMLButtonElement)) return;
  const {action="",value=""}=target.dataset;
  if (action==="saved-series-close" && connected && route.page==="saved-report" && !deferred) {
    saved.closeSeries();
    render();
    saved.focus(action);
    return;
  }
  if (diagnosing && !busy) {
    if (action==="diagnose") void task(async()=>{ await verification(null,await call("verify",{})); });
    if (action==="retry-local") void task(reopenIndex);
    if (action==="recover-local") void task(()=>reopenIndex("recovery"));
    if (action==="reports-local") void task(()=>reopenIndex("saved-reports"));
    return;
  }
  if (action==="stop-transfer") {
    transfers.stop();
    notice("已停止后续读取，未请求取消实验");
    return;
  }
  if (action==="copy") { void copy(value); return; }
  if (action==="menu") { toggleMenu(); return; }
  if ((action==="pick-files" || action==="unpick-files") && target.form) {
    if (fileSelection(target.form,action==="pick-files")) {
      invalidate();
      try { capture(); } catch { /* Preserve incomplete fields while editing. */ }
    }
    return;
  }
  if (!busy && connected) void task(()=>press(action,value));
});

document.addEventListener("submit",event=>{
  event.preventDefault();
  const form=event.target;
  if (form instanceof HTMLFormElement && savedPage(route.page) && connected && !busy && !deferred) {
    if (!form.reportValidity()) return;
    const fields=new FormData(form);
    if (form.id==="saved-search") {
      const key=String(fields.get("report"));
      if (!/^[0-9a-f]{64}$/.test(key)) return;
      if (route.key===key && route.page==="saved-report") void task(()=>load(true));
      else go("saved-report/"+key);
    } else if (form.id==="saved-column") void task(()=>press("saved-curve",String(fields.get("field"))));
    else if (form.id==="saved-jump") void task(()=>press("saved-point",String(fields.get("row"))));
    else if (form.id==="report-series-form") void task(()=>press("saved-series-preview",""));
    return;
  }
  if (form instanceof HTMLFormElement && viewingMatrix() && !busy) {
    if (form.id==="matrix-form") void task(()=>matrix.preview(form,viewingMatrix));
    if (form.id==="matrix-search") {
      const field=form.querySelector("input");
      if (field?.reportValidity()) {
        if (field.value===route.key) void task(()=>load(true));
        else go("matrix/"+field.value);
      }
    }
    return;
  }
  if (form instanceof HTMLFormElement && form.id==="recovery-search") {
    const field=form.querySelector("input");
    if (field && connected && !busy && route.page==="recovery" && field.reportValidity()) {
      if (field.value===route.key) void task(()=>load(true));
      else go("recovery/"+field.value);
    }
    return;
  }
  if (!(form instanceof HTMLFormElement) || form.id!=="experiment") return;
  void task(()=>prepare(form,false));
});

/** @param {HTMLFormElement} form @param {boolean} offline */
async function prepare(form,offline) {
    draft=readForm(form,true,offline);
    const request=revision;
    const baseline=base?{...base.source,mode:base.mode}:undefined;
    const result=await call(offline?"save-draft":"plan",{
      settings:draft,baseline,checked:inputReview?.checked || undefined
    });
    const index=await readIndex(result.id);
    if (revision!==request || !form.isConnected || currentRoute().page!=="new") {
      notice("表单已更改，请重新预览");
      return;
    }
    if (offline && result.local_source) {
      applyIndex(index);
      useDraft(draft,result.local_source,result);
      byId("preview").scrollIntoView({block:"nearest"});
      notice("已保存冻结草稿，无网络请求和提交权限");
      return;
    }
    plan=result;
    applyIndex(index);
    const box=byId("preview");
    updatePreview();
    box.scrollIntoView({block:"nearest"});
    notice(plan?.can_launch?"计划已生成，等待确认":"请查看放置条件");
}

document.addEventListener("input",event=>{
  const control=event.target;
  if (!(control instanceof HTMLInputElement || control instanceof HTMLSelectElement ||
    control instanceof HTMLTextAreaElement)) return;
  if (control.form?.id==="matrix-form") matrix.invalidate();
  if (control.form?.id==="report-series-form") saved.editSeries(control.form,control.name);
  if (control.form?.id==="experiment") {
    if (control.id==="file-filter") { fileSelection(control.form); return; }
    if (control.id==="reference-filter" || control.id==="reference-selected") {
      referenceSelection(control.form); return;
    }
    if (control.name.startsWith("resource.")) referenceSelection(control.form);
    invalidate();
    if (control.name==="gpu_count") {
      const gpu=control.value!=="0";
      control.form.querySelectorAll('[id^="gpu-binding-"]').forEach((row,i)=>{
        if (row instanceof HTMLElement) row.hidden=i>=Number(control.value);
      });
      byId("dual-policy").hidden=Number(control.value)<2;
      byId("gpu-fields").hidden=!gpu;
      byId("gpu-policy").hidden=!gpu;
      if (gpu) {
        const imports=/** @type {HTMLInputElement} */ (control.form.elements.namedItem("imports"));
        if (!imports.value.trim()) imports.value="torch";
      }
    }
    if (control.name==="files" || control.name==="entry") fileSelection(control.form);
    try { capture(); } catch { /* Keep incomplete argv in place until form validation. */ }
  } else if (control.form?.id==="asset-filter") {
    const values=new FormData(control.form);
    for (const key of /** @type {(keyof ResourceFilter)[]} */(["node","kind","query"])) {
      resourceFilter[key]=String(values.get(key) || "");
    }
    mount(byId("asset-list"),resourceRows(data,resourceFilter));
  } else if (control.form?.id==="filters") {
    const values=new FormData(control.form);
    for (const key of /** @type {(keyof Filters)[]} */(Object.keys(filter))) {
      filter[key]=String(values.get(key) || "");
    }
    mount(byId("filtered"),filtered(data,filter,selected));
  } else if (control.id==="log-query" && detail) {
    query=control.value;
    const log=pages.view(detail.logs[stream]);
    const result=logText(log,query);
    mount(byId("log-text"),result.content);
    byId("log-count").textContent=result.summary;
    const find=shell.querySelector('[data-action="log-find"]');
    if (find instanceof HTMLButtonElement) find.disabled=!query.trim() || !log.before;
  }
});

document.addEventListener("change",event=>{
  const target=event.target;
  if (target instanceof HTMLSelectElement && target.form?.id==="saved-column") {
    if (connected && !busy && route.page==="saved-report" && saved.choose(target.value)) {
      render();
      shell.querySelector("#saved-column select")?.closest("select")?.focus({preventScroll:true});
    }
    return;
  }
  if (target instanceof HTMLSelectElement && target.id==="recovery-limit") {
    if (connected && !busy && route.page==="recovery") void task(()=>press("recovery-limit",target.value));
    return;
  }
  if (route.page==="agent" && target instanceof HTMLElement && target.closest("#share-options")) {
    shareOptions(data);
    return;
  }
  if (target instanceof HTMLSelectElement && target.id==="file-run") {
    scopeFiles(fileProject,target.value || null,target.id);
    return;
  }
  if (target instanceof HTMLSelectElement && target.id==="file-project") {
    scopeFiles(target.value || null,null,target.id);
    return;
  }
  if (target instanceof HTMLInputElement && target.name==="task-file") {
    updateBatch();
    return;
  }
  if (target instanceof HTMLSelectElement && target.closest("#queue-filters")) {
    if (target.id==="queue-scope") queueQuery.scope=target.value;
    if (target.id==="queue-project") queueQuery.project=target.value || null;
    if (target.id==="queue-priority") queueQuery.priority=target.value===""?null:Number(target.value);
    queueQuery.page=0;
    if (busy) deferred=true;
    else void task(async()=>{
      await load();
      document.getElementById(target.id)?.focus({preventScroll:true});
    });
    return;
  }
  if (target instanceof HTMLSelectElement && target.id==="recipe") {
    const load=shell.querySelector('.recipe-select [data-action="use-template"]');
    if (load instanceof HTMLButtonElement) load.disabled=!target.value;
    return;
  }
  if (target instanceof HTMLInputElement && target.id==="only-different") {
    differences=target.checked;
    return;
  }
  if (target instanceof HTMLSelectElement && target.name==="metric" && target.dataset.run) {
    pendingSources.set(target.dataset.run,target.value);
    if (!busy) void task(applySources);
    return;
  }
  if (target instanceof HTMLSelectElement && target.name==="project" && target.form?.id==="experiment") {
    useDraft(initial(data,target.value),null);
    return;
  }
  if (target instanceof HTMLSelectElement && target.name==="sourceMode" && base && draft) {
    const frozen=target.value==="frozen";
    base.mode=frozen?"frozen":"current";
    if (frozen) draft.files=[...base.files];
    render();
    shell.querySelector("select[name=sourceMode]")?.closest("select")?.focus();
    return;
  }
  if (!(target instanceof HTMLInputElement) || target.name!=="compare") return;
  if (target.checked && selected.length>=4) {
    target.checked=false;
    notice("一次最多选择 4 个实验");
    return;
  }
  selected=target.checked?[...selected,target.value]:selected.filter(key=>key!==target.value);
  updateTray();
});

window.addEventListener("hashchange",()=>{
  if (savedPage(route.page)) saved.leave();
  if (busy && modal.open && (savedPage(route.page) || savedPage(currentRoute().page) || files || route.page==="matrix" || route.page==="detail" && route.pane==="outputs")) modal.close("close");
  if (transfers.current && !transfers.present(transfers.current)) transfers.stop();
  if (diagnosing && !busy && (currentRoute().page==="recovery" || savedPage(currentRoute().page))) {
    diagnosing=false;
    connected=true;
  }
  if (!connected) return;
  if (busy) { deferred=true; return; }
  void task(()=>load(true));
});

document.addEventListener("keydown",event=>{
  if (event.target instanceof HTMLInputElement && ["file-filter","reference-filter"].includes(event.target.id) &&
      event.key==="Enter" && !event.isComposing) {
    event.preventDefault();
    return;
  }
  if (event.target instanceof SVGElement && event.target.hasAttribute("data-sample") && detail &&
      !busy && route.page==="detail" && (event.key==="Enter" || event.key===" ")) {
    event.preventDefault();
    inspectSample(detail,Number(event.target.getAttribute("data-sample")));
    return;
  }
  if (connected && !busy && !modal.open && route.page==="saved-report" && !event.altKey && !event.ctrlKey && !event.metaKey) {
    const ordinal=saved.inspect(event);
    if (ordinal!==null) void task(()=>press("saved-point",String(ordinal)));
    if (event.defaultPrevented) return;
  }
  if (event.key==="Escape" && document.body.classList.contains("menu-open")) toggleMenu();
  if (busy || !connected || modal.open || event.metaKey || event.altKey || event.ctrlKey || event.isComposing ||
      event.target instanceof HTMLElement && event.target.matches("input,textarea,select,[contenteditable]")) return;
  if (event.key==="g") go("home");
  if (event.key==="n") go("new");
  if (event.key==="/") {
    event.preventDefault();
    if (route.page==="runs") shell.querySelector("input[name=query]")?.closest("input")?.focus();
    else void task(async()=>{
      transfers.stop();
      history.pushState(null,"","#runs");
      await load(true);
      shell.querySelector("input[name=query]")?.closest("input")?.focus();
    });
  }
});

document.addEventListener("visibilitychange",()=>{
  if (document.visibilityState!=="visible") transfers.stop();
  if (document.visibilityState!=="visible" || busy || !connected || modal.open) return;
  if (savedPage(route.page)) return;
  if (route.page==="recovery") { recovery.showAge(); return; }
  if (due || (data?.next_change && Date.now()>=Date.parse(data.next_change))) void task(age);
  else if (messages && route.page==="agent") void task(()=>refreshMailbox(messages?.page || 0));
  else if (["home","nodes"].includes(route.page)) void task(()=>load());
});
window.addEventListener("pagehide",()=>transfers.stop());

void task(async()=>{
  await pair();
  connected=true;
  await load(true);
});
