/** Bounded projections of the same Run outputs, with reversible local-only intents. */
import {button,bytes,empty,explain,hash,html,icon,link,nodeName,short,status,time} from "./common.js";

const kinds={log:"日志",artifact:"结果",checkpoint:"检查点"};
const resultTabs={all:"全部文件",artifact:"结果文件",checkpoint:"检查点",log:"日志",verified:"已核验"};
const syncTabs={pending:"待取回",saved:"本机待办",partial:"部分取回",issue:"异常与截断",verified:"已核验",all:"全部"};
const stages={
  INDEXED:["远端索引","warn"],PARTIAL:["部分取回","blue"],AWAITING_VERIFICATION:["待验尾","warn"],
  VERIFIED:["完整核验","good"],PENDING:["待取回","muted"],UNAVAILABLE:["不可用","bad"],UNSEALED:["待封存","muted"]
};

/** @param {string} page @param {string} key */
export function scope(page,key) {
  const sync=page==="sync";
  const fallback=sync?"pending":"all";
  return Object.hasOwn(sync?syncTabs:resultTabs,key)?key:fallback;
}

/** @param {Dashboard} data @param {SyncItem} item @param {boolean} sync */
function row(data,item,sync) {
  const [label,tone]=stages[item.state];
  const pane=item.kind==="log"?"logs":"outputs";
  const amount=item.bytes ?? item.available;
  const source=item.kind==="checkpoint";
  const key=item.key;
  const hint=item.recovery_error || item.last_error;
  return html`<tr class="sync-row" data-kind="${item.kind}">
    <td data-name="文件"><a class="run-link" href="#detail/${item.run}/${pane}">
      <strong>${item.name}</strong><span class="sub">${kinds[item.kind]} · ${nodeName(data,item.host)}</span>
    </a></td>
    <td data-name="来源"><a class="text-link" href="#detail/${item.run}">${item.project}</a>
      <span class="sub">${item.group} · <code title="${item.run}">${short(item.run,8)}</code></span></td>
    <td data-name="状态"><span class="state ${tone}" title="${item.state}">${label}</span>
      ${item.truncated && html`<span class="sub danger-text">已截断</span>`}
      ${item.error && html`<span class="sub">${explain(item.error)}</span>`}
      ${sync && !item.verified && !item.error && html`<span class="sub">${hint?explain(hint):
        source?"需独立传输许可":item.can_read?"需确认读取":"等待原尝试核对"}</span>`}</td>
    <td data-name="本机 / 远端"><span class="progress-size" title="${item.offset} B / ${amount??"未知"}">${bytes(item.offset)} / ${bytes(amount)}</span>
      ${amount!=null && amount>0 && html`<progress aria-label="${item.name} 本机进度" max="${amount}" value="${item.offset}"></progress>`}
      ${sync?html`<span class="sub">核验 ${bytes(item.verified_bytes)} · 余 ${bytes(item.pending)}</span>`:
        item.sha256?html`<span class="sub">SHA-256 ${hash(item.sha256,10)}</span>`:
        item.identity?html`<span class="sub">身份 ${hash(item.identity,10)}</span>`:""}</td>
    <td data-name="最近操作">${item.synced_at?html`取回 ${time(item.synced_at)}`:
        item.indexed?"已登记索引":"尚未取回"}
      ${item.saved_at && html`<span class="sub">${item.saved?"加入":"移除"}待办 ${time(item.saved_at)}</span>`}
    </td>
    <td data-name="操作"><div class="task-actions">
      ${(item.can_save || (item.saved && !item.verified)) && button("task-save",item.saved?"移出待办":"加入待办",
        "","small",key,!data.sync_available,"只更改本机待办，未授权联网")}
      ${item.can_read && button("task-read",item.can_collect?(item.offset?"继续取回":"核对取回"):"增量读取",
        "down","small",key,false,"先核对本次范围和连接预算")}
      ${link("detail/"+item.run+"/"+pane,item.verified?"查看":"核对","right","text-link small")}
    </div></td>
  </tr>`;
}

/** @param {Dashboard} data @param {SyncPage} model @param {boolean} sync */
export function library(data,model,sync) {
  const root=sync?"sync":"results";
  const other=sync?"results":"sync";
  const totals=data.sync;
  const mode=scope(root,model.mode);
  return html`<div class="library">
    <div class="sync-intro">
      <div><strong>${sync?"原尝试 → 本机副本":"本机结果索引"}</strong>
        <p>${sync?"加入待办只记录意图。每次联网另行核对，停读后保留进度。":
          "核验来自末次完整读取。远端索引只证明当时的文件身份和大小。"}</p></div>
      <div class="actions">${button("verify","本机自检","shield","small")}
        ${link(other,sync?"结果与检查点":"同步中心","right")}</div>
    </div>
    <dl class="summary-strip panel">
      <div><dt>已核验副本</dt><dd>${totals.verified} <small>/ ${totals.total}</small></dd></div>
      <div><dt>完整核验字节</dt><dd>${bytes(totals.verified_bytes)}</dd></div>
      <div><dt>未取回字节</dt><dd>${bytes(totals.pending_bytes)}
        ${totals.unknown_sizes>0 && html`<small>另 ${totals.unknown_sizes} 项未知</small>`}</dd></div>
      <div><dt>仅检查点索引</dt><dd>${totals.indexed}</dd></div>
      <div><dt>不可用</dt><dd>${totals.unavailable}</dd></div>
    </dl>
    ${!model.available && html`<p role="alert">本机待办历史无法核对，请先自检。原文件记录仍可查阅。</p>`}
    <div id="transfer" hidden></div>
    <nav class="tabs" aria-label="文件范围">${Object.entries(sync?syncTabs:resultTabs).map(([k,v])=>html`
      <a href="#${root}/${k}" class="${mode===k?"active":""}" aria-current="${mode===k?"page":"false"}">${v}</a>`)}</nav>
    <div class="panel">
      <div class="spread library-count"><span>${model.count} 项 · 第 ${model.page+1} / ${model.last+1} 页</span>
        <div class="actions">
          ${model.last>0 && [
            button("task-page","上一页","back","small",String(model.page-1),model.page===0),
            button("task-page","下一页","right","small",String(model.page+1),model.page===model.last)
          ]}
        </div>
      </div>
      ${!model.items.length?empty(mode==="saved"?"没有本机待办":"当前范围没有文件",
        mode==="saved"?"在未取回的文件旁选择「加入待办」。恢复连接后仍需明确批准。":"选择其他范围，或在实验详情核对输出策略。","box"):
        html`<div class="table-wrap"><table class="task-table"><thead><tr>
          <th>文件</th><th>实验 / 组</th><th>状态</th><th>本机 / 远端</th><th>最近操作</th><th>操作</th>
        </tr></thead><tbody>${model.items.map(item=>row(data,item,sync))}</tbody></table></div>`}
    </div>
    <p class="micro sync-foot">${icon("shield",14)} 来源限原 Attempt 输出。各项本机进度包含已记录的部分文件，
      完整核验另计。已核验的截断日志只覆盖封存范围。检查点内容需单独的传输能力和批准。</p>
  </div>`;
}

/** @param {Dashboard} data */
export function resources(data) {
  return html`<section class="resource-directory">
    <div class="section-heading"><div><h2>节点登记与调查</h2><span class="micro">选择节点查看指纹和运行时证据</span></div>
      ${link("projects","项目与源码","source")}</div>
    <div class="panel"><div class="table-wrap"><table class="resource-table">
      <thead><tr><th>节点</th><th>已有环境</th><th>数据与模型目录</th><th>证据</th><th>最近时间</th></tr></thead>
      <tbody>${data.nodes.map(n=>{
        const local=n.registration;
        const envs=local?local.environments.map(e=>e.name+" · "+e.python):
          n.environments.map(e=>e.name+(e.python?" · Python "+e.python:"")+(e.torch?" · Torch "+e.torch:""));
        const refs=local?local.resources:n.resources.map(r=>r.name);
        return html`<tr>
          <td data-name="节点">${link("nodes/"+n.key,nodeName(data,n.key),"nodes")}</td>
          <td data-name="环境">${envs.length?envs.map(v=>html`<div>${v}</div>`):"暂无可见登记"}</td>
          <td data-name="资源">${refs.length?refs.join(" · "):"暂无可见登记"}</td>
          <td data-name="证据">${local?status("DRAFT","仅本机登记"):n.survey_error?status("UNKNOWN","调查失败"):
            !n.survey_at?status("NEVER_OBSERVED"):status(n.survey_fresh?"FRESH":"STALE")}</td>
          <td data-name="时间">${time(local?.at || n.survey_at,true)}</td>
        </tr>`;
      })}</tbody>
    </table></div>
    ${!data.nodes.length && empty("没有登记节点","先在本机核对已有 SSH 库存，再登记逻辑目录和环境。","nodes")}</div>
    <p class="micro sync-foot">登记只说明本机关联。选择环境前检查所属节点、调查新鲜度和原实验的启动回执。
      目录核验不检查数据集每一个文件。配置更新请先在本机暂存并审阅。</p>
  </section>`;
}
