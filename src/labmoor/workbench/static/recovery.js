import {call,LocalError} from "./api.js";
import {button,bytes,explain,hash,html,link,mib,note,pairRow,short,status,time,zone} from "./common.js";

const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const phases={
  PREPARING:"准备中",IN_FLIGHT:"发送待核对",AMBIGUOUS:"提交待核对",OBSERVED:"已有观测",
  SUCCEEDED:"已完成",FAILED:"失败",CANCELLED:"已取消",REJECTED:"已拒绝",NOT_SENT:"未发送"
};
const fences={BEFORE:"未越过发送围栏",CROSSED:"已放行发送",UNSENT:"确认未发送"};
const proofs={NONE:"暂无凭证",RECEIPT:"接收回执",TERMINAL:"终态证据",REFUSAL:"拒绝存档",
  ABSENCE:"可靠缺位证明",UNSENT:"未发送记录"};
const changes={BOOT_CHANGED:"启动身份变化",NODE_CHANGED:"节点身份变化",
  STORAGE_CHANGED:"存储身份变化",STORAGE_UNVERIFIED:"存储身份未核实"};
const issues={DEPLOYMENT_DRIFT:"部署变化",IDENTITY_REVIEW:"身份待核对",
  RUNNER_REVIEW:"Runner 存档待核对",SURVEY_REVIEW:"调查记录待核对"};
const steps={
  CHECK_SENDER:"先核对原发送端是否仍在准备。保留台账，勿重复提交。",
  UNSENT:"核对原未发送记录和批准范围。",
  REVIEW_RESULT:"核对原实验的终态证据与结果。",
  REVIEW_REFUSAL:"核对原实验的拒绝或缺位依据。",
  REVIEW_IDENTITY:"先核对原登记、部署与观测中的身份变化，保留原尝试。",
  VERIFY_CANCEL:"核对原尝试的取消结果。发出取消请求不代表已取消。",
  RECONCILE_ORIGINAL:"核对原尝试的接收凭证和最近状态。勿另行重投。",
  OBSERVE:"继续留意原尝试的后续观测。"
};

/** @param {unknown} v */
function utc(v) {
  return typeof v==="string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(v) &&
    Number.isFinite(Date.parse(v));
}

/** @param {number} n */
function count(n) { return Number.isSafeInteger(n) && n>=0; }

/** @param {string} s @param {RegExp} pattern */
function valid(s,pattern) { return typeof s==="string" && pattern.test(s); }

// Only the closed, redacted wire schema may enter the evidence viewer.
const rowKeys=new Set(("run attempt node phase execution observation control created_at release_at "+
  "accepted_at started_at observed_at finished_at held cpu memory_mib gpu_slots storage_bytes "+
  "fence proof changes issues next_step").split(" "));
const pageKeys=new Set("format at network scope total held cpu memory_mib gpu_slots items next evidence".split(" "));

/** @param {object} data @param {Set<string>} keys */
function exact(data,keys) {
  const names=Object.keys(data);
  return names.length===keys.size && names.every(key=>keys.has(key));
}

/** @param {RecoveryRow} r */
function validRow(r) {
  return !!r && exact(r,rowKeys) && valid(r.run,uuid) && valid(r.attempt,uuid) &&
    valid(r.node,/^[0-9a-f]{20}$/) && typeof r.held==="boolean" &&
    [r.cpu,r.memory_mib,r.gpu_slots].every(count) && valid(r.storage_bytes,/^(0|[1-9]\d*)$/) &&
    utc(r.created_at) && [r.release_at,r.accepted_at,r.started_at,r.observed_at,r.finished_at]
      .every(value=>value===null || utc(value)) &&
    typeof r.phase==="string" && Object.hasOwn(phases,r.phase) &&
    ["UNKNOWN","STARTING","RUNNING","SUCCEEDED","FAILED","CANCELLED","REJECTED","NOT_SENT"].includes(r.execution) &&
    ["FRESH","STALE","UNREACHABLE","NEVER_OBSERVED"].includes(r.observation) &&
    ["NONE","CANCEL_REQUESTED"].includes(r.control) &&
    typeof r.fence==="string" && Object.hasOwn(fences,r.fence) &&
    typeof r.proof==="string" && Object.hasOwn(proofs,r.proof) &&
    typeof r.next_step==="string" && Object.hasOwn(steps,r.next_step) &&
    Array.isArray(r.changes) && r.changes.every(key=>typeof key==="string" && Object.hasOwn(changes,key)) &&
    Array.isArray(r.issues) && r.issues.every(key=>typeof key==="string" && Object.hasOwn(issues,key));
}

/** @param {RecoveryPage} page @param {RecoveryQuery} query */
function validPage(page,query) {
  if (!page || !exact(page,pageKeys) || page.format!=="research-recovery-1" ||
      page.network!==false || !utc(page.at) || !valid(page.evidence,/^[0-9a-f]{64}$/) ||
      ![page.total,page.held,page.cpu,page.memory_mib,page.gpu_slots].every(count) ||
      page.held>page.total || !Array.isArray(page.items) || !page.items.every(validRow)) return false;
  const rows=page.items;
  if (query.run) return page.scope==="ONE" && page.next===null && page.total===1 &&
    rows.length===1 && rows[0].run===query.run && page.held===Number(rows[0].held);
  const size=query.limit ?? 10;
  return page.scope==="HELD" && rows.length<=Math.min(page.held,size) &&
    (query.before || (rows.length===Math.min(page.held,size) && !!page.next===(page.held>size))) &&
    new Set(rows.map(r=>r.run)).size===rows.length && rows.every(r=>r.held && r.run!==query.before) &&
    (page.next===null || rows.length===size && page.next===rows.at(-1)?.run && valid(page.next,uuid));
}

/** @type {RecoveryPage|null} */
let snapshot=null;
/** @type {(string|null)[]} */
let cursors=[null];
let limit=10;
let error="";
let expiry=0;

export function stop() {
  window.clearTimeout(expiry);
}

/** @param {string} run @param {string} action @param {string} value */
export async function read(run,action="",value="") {
  stop();
  if (!run) {
    if (action==="recovery-next" && snapshot?.next) cursors.push(snapshot.next);
    if (action==="recovery-prev" && cursors.length>1) cursors.pop();
    if (action==="recovery-limit" && ["5","10","25"].includes(value)) limit=Number(value);
    if (action==="recovery-first" || action==="recovery-limit") cursors=[null];
  }
  snapshot=null;
  error="";
  if (run && !uuid.test(run)) { error="INVALID_RUN"; return; }
  const before=cursors.at(-1);
  const query=run?{run}:before?{before,limit}:{limit};
  try {
    const result=await call("recovery",query);
    if (validPage(result,query)) snapshot=result;
    else error="RECOVERY_RESPONSE";
  } catch (err) {
    if (err instanceof LocalError && ["SESSION_REQUIRED","PAIRING_DENIED","PAIRING_EXPIRED","BROWSER_CHANGED","BROWSER_STORAGE"].includes(err.code))
      throw err;
    error=err instanceof LocalError?err.code:"RECOVERY_RESPONSE";
  }
}

// A snapshot never polls or turns an old observation into a new remote fact.
export function showAge() {
  stop();
  const banner=document.getElementById("recovery-age");
  if (!snapshot || !banner) return;
  const times=snapshot.items.filter(r=>r.observation==="FRESH" && r.observed_at)
    .map(r=>Date.parse(r.observed_at || ""));
  const wait=Math.min(Date.parse(snapshot.at),...times)+60000-Date.now();
  if (wait>0 && wait<=60000) expiry=window.setTimeout(showAge,wait+10);
  else banner.hidden=false;
}

/** @param {RecoveryRow} r */
function alerts(r) {
  const flags=[...r.changes.map(k=>changes[k]),...r.issues.map(k=>issues[k])];
  return html`${flags.length>0 && note(flags.join(" · ")+(r.held?"。本机预留仍保留。":"。"),"warn")}`;
}

/** @param {RecoveryRow} r */
function states(r) {
  return html`<div class="inline">
    <span class="state ${r.held?"warn":"muted"}">${r.held?"仍预留":"未预留"}</span>
    ${status(r.execution)}
    ${status(r.observation,r.observation==="FRESH"?"读取时有效":r.observation==="UNREACHABLE"?"观测不可达":"")}
    ${r.control==="CANCEL_REQUESTED" && status(r.control)}
  </div>`;
}

/** @param {RecoveryRow} r */
function resources(r) {
  return html`<span>申请 ${r.cpu} 核 · ${mib(r.memory_mib)} · GPU × ${r.gpu_slots}</span>
    <span>存储毛计费 ${bytes(r.storage_bytes)}</span>`;
}

/** @param {RecoveryRow} r */
function card(r) {
  return html`<article class="recovery-row">
    <div class="spread">
      <h3>${link("recovery/"+r.run,"Run "+short(r.run,12),"flask")}</h3>
      ${states(r)}
    </div>
    <div class="recovery-meta small">
      <span>节点 ${hash(r.node)}</span><span>Attempt ${hash(r.attempt)}</span>${resources(r)}
    </div>
    <div class="recovery-meta small">
      <span>${phases[r.phase]} · ${fences[r.fence]} · ${proofs[r.proof]}</span>
      <span>最近观测 ${time(r.observed_at,true)}</span>
    </div>
    ${alerts(r)}
    <div class="spread"><span>${steps[r.next_step]}</span>
      <a class="btn small" href="#recovery/${r.run}" aria-label="核对证据 ${r.run}">核对证据</a>
    </div>
  </article>`;
}

/** @param {RecoveryRow} r */
function single(r) {
  const stages=[
    ["本机批准",r.created_at],["放行发送",r.release_at],["记录接收",r.accepted_at],
    ["入口放行",r.started_at],["最近观测",r.observed_at],["记录终态",r.finished_at]
  ];
  return html`<section class="panel pad recovery-one">
    <div class="spread"><h2>原尝试</h2>${states(r)}</div>
    <div class="recovery-meta">${resources(r)}</div>
    ${alerts(r)}
    <div class="recovery-advice"><strong>下一步</strong> ${steps[r.next_step]}</div>
    <div class="recovery-columns">
      <div><h3>分步证据 · <span data-recovery-zone>${zone()}</span></h3>
        <ol class="recovery-stages">${stages.map(([stage,at])=>html`
          <li class="${at?"recorded":""}"><span>${stage}</span>${at?time(at,true):"暂无记录"}</li>`)}
        </ol>
        <p class="micro">放行发送仅指越过发送围栏。空白时间不能证明未发送、未接收或未执行。</p>
      </div>
      <div><h3>台账记录</h3>
        <dl class="facts">
          ${pairRow("Run",html`<code>${r.run}</code>`)}
          ${pairRow("Attempt",html`<code>${r.attempt}</code>`)}
          ${pairRow("节点引用",html`<code>${r.node}</code>`)}
          ${pairRow("阶段",phases[r.phase])}
          ${pairRow("发送围栏",fences[r.fence])}
          ${pairRow("核对依据",proofs[r.proof])}
          ${pairRow("控制",r.control==="NONE"?"无本机取消请求记录":"已请求取消")}
        </dl>
      </div>
    </div>
    <div class="spread">
      <span class="micro">原实验详情沿用工作台权限，可能显示项目和日志。</span>
      ${link("detail/"+r.run,"打开原实验详情","flask","btn")}
    </div>
  </section>`;
}

/** @param {RecoveryPage} page */
function list(page) {
  return html`<section class="panel pad recovery-summary">
    <div class="spread"><h2>本控制根的研究任务</h2><span class="small">共 ${page.total} 项，含已结束记录</span></div>
    <div class="budget-grid">
      <div><span>仍预留</span><strong>${page.held} 项</strong></div>
      <div><span>CPU 预留</span><strong>${page.cpu} 核</strong></div>
      <div><span>主存预留</span><strong>${mib(page.memory_mib)}</strong></div>
      <div><span>GPU 卡位</span><strong>${page.gpu_slots} 个</strong></div>
    </div>
    <p class="micro">跨页合计，不含旧队列、其他控制根和用户。卡位按申请计，未去重。不能据此判断站点空闲容量。</p>
  </section>
  <section class="panel recovery-list">
    <div class="spread panel-heading"><h2>仍预留的尝试</h2>
      <label class="inline">每页 <select id="recovery-limit">
        ${[5,10,25].map(size=>html`<option value="${size}" ${size===limit?"selected":""}>${size} 项</option>`)}
      </select></label>
    </div>
    ${page.items.length?page.items.map(card):html`<div class="empty">
      <strong>${page.held?"本页已无记录，请回首页刷新":"本机台账中没有仍预留的研究任务"}</strong>
      可输入原 Run 核对已结束或未发送的记录。
    </div>`}
    <div class="spread panel-heading">
      <p class="micro">第 ${cursors.length} 页 · 本页 ${page.items.length} 项 · 按预留倒序，变更请回首页查看。</p>
      <div class="actions">${button("recovery-first","回首页刷新","refresh","small")}
        ${button("recovery-prev","上一页","back","small","",cursors.length===1)}
        ${button("recovery-next","下一页","right","small","",!page.next)}
      </div>
    </div>
  </section>`;
}

function unavailable() {
  const reason=error==="INVALID_RUN"?"请提供完整的 Run UUID。":error==="RECOVERY_RESPONSE"?
    "返回的快照不完整或与核对范围不符。":explain(error);
  return html`<section class="panel pad" role="alert">
    <h2>无法核对预留</h2><p>${reason} ${reason!==error && html`<code>${error}</code>`}</p>
    <p>读取失败不表示没有预留。请保留原控制根与台账，勿重复提交或释放资源。</p>
    <div class="actions">${button("reload","重新核对","refresh")}
      ${button("recovery-first","回首页刷新")}</div>
  </section>`;
}

/** @param {string} run */
export function content(run) {
  const page=snapshot;
  return html`<div class="recovery">
    <div class="spread recovery-intro">
      <div><strong>只读核对 · 仅本机台账</strong>
        ${page && html`<p>快照 ${time(page.at,true)} <span data-recovery-zone>${zone()}</span></p>`}
      </div>
      <form id="recovery-search" class="actions" autocomplete="off">
        <label for="recovery-run">原 Run</label>
        <input id="recovery-run" required pattern="${uuid.source}" spellcheck="false"
          placeholder="输入完整 Run UUID" title="请填写完整的 36 位小写 Run UUID">
        <button class="btn" type="submit">核对单项</button>
      </form>
    </div>
    <p class="micro">未连接远端，不自动更新。观测过期或不可达不能证明任务失败或未接收。取消请求须以终态证据核对。</p>
    <div id="recovery-age" role="status" hidden>${note("快照或观测已过期，请重新读取台账。状态仅反映上次读取时的记录。","warn")}</div>
    ${page?html`
      ${run?single(page.items[0]):list(page)}
      <p class="micro">存储为原尝试逐项毛计费，未抵扣另行测量，不能用于整节点结算或批准。</p>
      <details class="panel pad recovery-proof">
        <summary>脱敏原文与快照摘要</summary>
        <p class="micro">仅用于核对本次输出，不授予操作权限。原文时间为 UTC。</p>
        <div class="inline">SHA-256 ${hash(page.evidence,16)}</div>
        <pre class="code-block" tabindex="0">${JSON.stringify(page,null,2)}</pre>
      </details>`:unavailable()}
  </div>`;
}
