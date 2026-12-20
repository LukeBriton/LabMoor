/** Paired operator view. Display references are separate from private client keys. */
import {button,byId,empty,html,icon,link,mib,mount,nodeName,runtimeLimit,short,time} from "./common.js";

const labels={PENDING:"等待审核",EXPIRED:"已过期",DECLINED:"已拒绝",APPROVED:"已批准，待核对",
  RETURNED:"操作已返回",CHECK_REQUIRED:"结果待核对"};
const states={ACTIVE:"共享中",CLOSED:"已撤销",EXPIRED:"已到期"};

/** @param {Dashboard} data @param {AgentShare} item @param {number} number */
function experiment(data,item,number) {
  const id=item.runs[number-1];
  const row=data.runs.find(r=>r.run===id);
  return link("detail/"+id, "实验 "+number+" · "+(row?.project || "")+" "+short(id,8));
}

/** @param {Dashboard} data @param {AgentShare} item @param {AgentRequest} row */
function proposal(data,item,row) {
  const waiting=row.state==="PENDING" && item.state==="ACTIVE";
  const state=row.state==="PENDING" && !waiting?"已关闭":labels[row.state];
  const value=item.share+"/"+row.number;
  return html`<div class="agent-line">
    <div><b>请求 ${row.number} · ${row.operation==="status"?"核对原尝试":"读取文件 "+row.object}</b>
      <span class="sub">${experiment(data,item,row.run)}</span></div>
    <div><b>${state}</b><span class="sub">${waiting?"截止":"提出于"} ${time(waiting?row.expires:row.issued,true)}</span></div>
    <div class="actions">${waiting && [
      button("agent-decline","拒绝","","small",value),
      button("agent-review","审核连接","shield","small primary",value)
    ]}${!waiting && link("detail/"+item.runs[row.run-1]+(row.operation==="sync"?"/outputs":"/history"),"核对记录","right")}</div>
  </div>`;
}

/** @param {Dashboard} data @param {AgentShare} item */
function share(data,item) {
  const scope=item.scope;
  const active=item.state==="ACTIVE";
  const rights=["本机只读查询",scope.metrics?"摘要分数":"",scope.logs.length?"数值日志 · 实验 "+scope.logs.join("、"):"",
    scope.prepare?"创建草稿":"",scope.request?"提出请求":""].filter(Boolean);
  return html`<article class="panel pad agent-card">
    <div class="spread">
      <div class="inline"><h3>共享 <code>${short(item.share,8)}</code></h3>
        <span class="state ${active?"good":"muted"}">${states[item.state]}</span></div>
      <div class="actions"><span class="micro">截止 ${time(scope.expires,true)}</span>
        ${active && button("agent-revoke","撤销共享","stop","small",item.share)}</div>
    </div>
    <dl class="agent-access">
      <dt>模型可见范围</dt><dd>${scope.runs} 个实验 · ${scope.hosts} 个节点 · ${scope.projects} 个项目</dd>
      <dt>权限</dt><dd>${rights.join("  /  ")}</dd>
      ${item.hosts.length>0 && html`<dt>节点顺序</dt><dd>${item.hosts.map(h=>nodeName(data,h)).join("、")}</dd>`}
      ${item.runs.length>0 && html`<dt>实验顺序</dt><dd class="actions">
        ${item.runs.map((_,i)=>experiment(data,item,i+1))}</dd>`}
    </dl>
    ${item.requests.length>0 && html`<h4>操作请求 · ${item.requests.length} / 8</h4>
      ${item.requests.map(r=>proposal(data,item,r))}`}
    ${item.drafts.length>0 && html`<h4>冻结源码草稿 · ${item.drafts.length} / 8</h4>
      ${item.drafts.map(d=>html`<div class="agent-line"><div><b>草稿 ${d.draft} · ${short(d.plan,8)}</b>
          <span class="sub">${experiment(data,item,d.run)}</span></div>
        <span>${d.budget.cpu} 核 · ${mib(d.budget.memory_mib)} · ${runtimeLimit(d.budget.seconds)}</span>
        <div class="actions">${d.state==="DRAFT"?button("agent-draft","载入配置","right","small",item.share+"/"+d.draft):
          html`<span class="micro">已替换或撤回</span>`}</div></div>`)}`}
  </article>`;
}

/** @param {Dashboard} data @param {StudyCard} card */
function studyCard(data,card) {
  const rights=card.state==="ACTIVE";
  const phases=/** @type {Record<string,string>} */({
    UNUSED:"未使用",SUCCEEDED:"成功",FAILED:"失败",CANCELLED:"已取消",NOT_SENT:"未发送",
    OBSERVED:"有回执",CHECK_REQUIRED:"需人工核对",REJECTED:"已拒绝",AMBIGUOUS:"回执不明",
    IN_FLIGHT:"发送中",PREPARING:"准备中"
  });
  const count=card.items.filter(i=>i.run && i.score!==null).length;
  return html`<article class="panel pad agent-card study-card">
    <div class="spread">
      <div class="inline"><h3>${nodeName(data,card.host)} · ${card.axis} · ${card.metric}</h3>
        <span class="state ${rights?"good":"muted"}">${rights?"已授权":card.state==="EXPIRED"?"授权已到期":"授权已撤销"}</span>
      </div>
      <div class="actions">
        ${count>=2 && button("agent-compare-study","对比已核验结果","compare","small",card.handle)}
        ${rights && button("agent-close-study","撤销试验授权","stop","small",card.handle)}
      </div>
    </div>
    <p class="micro">每项 ${card.cpu} 核 · ${mib(card.memory_mib)} · ${card.seconds} 秒　授权于 ${time(card.created,true)}
      ${rights && html`<br>启动截止 ${time(card.launch_before,true)}　访问截止 ${time(card.expires,true)}`}</p>
    ${card.items.map(item=>html`<div class="agent-line">
      <div><b>#${item.trial}　${card.axis} ${item.value}</b>
        <span class="sub">${phases[item.phase] || "待核对"} · 已核验 ${item.verified} / 3</span></div>
      <div>${item.score!==null?html`<b>${card.metric}　${Number(item.score.toPrecision(7))}</b>`:"暂无可核验末值"}
        ${rights && html`<span class="sub">剩余状态核对 ${item.checks} 次</span>`}</div>
      <div class="actions">${item.run && link("detail/"+item.run,"原实验 "+short(item.run,8),"right")}</div>
    </div>`)}
  </article>`;
}

/** @param {Dashboard} data @param {Inbox} model */
export function mailbox(data,model) {
  const count=model.items.filter(s=>s.state==="ACTIVE").flatMap(s=>s.requests).filter(r=>r.state==="PENDING").length;
  return html`<header class="section-heading">
    <div><h2>共享与请求</h2><span class="micro" role="status">本页 ${count} 项待审 · 共 ${model.total} 份共享</span></div>
    <div class="actions">${(model.more || model.page>0) && [
      button("agent-page","上一页","back","small",String(model.page-1),model.page===0),
      button("agent-page","下一页","right","small",String(model.page+1),!model.more)
    ]}${button("agent-refresh","刷新请求","refresh","small")}</div>
  </header>
  ${model.problems>0 && html`<p role="alert">有 ${model.problems} 份共享记录无法核验，请通过受信终端检查。</p>`}
  ${model.total===0?html`<div class="panel">${empty("暂无动态共享","可在下方生成预览参数。静态摘要由原命令单独管理。","log")}</div>`:
    model.items.map(item=>share(data,item))}
    <div class="section-heading"><h2>受托 CPU 对照实验</h2><span class="micro">共 ${model.studies.total} 份授权</span></div>
    ${model.studies.problems>0 && html`<p role="alert">部分授权记录无法核验，请通过受信终端检查。</p>`}
    ${model.studies.rows.map(card=>studyCard(data,card))}
    <details class="panel asset-help">
      <summary>如何让 Codex 在批准范围内选择试验、监督和画图</summary>
      <p>先审查程序和资源预算，在节点页核准最新调查。操作员在本机用 <code>research study</code>
        预览并确认单个数值参数的候选值，再单独配置 <code>agent --study</code>。
        该权限可启动真实实验，普通限时共享无法启动。每个选项只允许一次。</p>
      <p>使用 <code>labmoor_get_study</code> 选择选项，随后调用 <code>labmoor_run_trial</code> 和
        <code>labmoor_supervise_trial</code>。未决时先核对原实验。读取已核验指标用
        <code>labmoor_analyze_study</code>，生成本机图表用 <code>labmoor_plot_study</code>。
        本页只读本机结果并可撤销许可，不能重新批准或重投。</p>
    </details>`;
}

/** @param {Dashboard} data @param {Inbox} model */
export function agent(data,model) {
  return html`<div class="agent-page">
    <p class="agent-intro">${icon("shield")} 模型可能在外部处理信息。默认关闭共享，模型不能批准连接。
      本页显示的实验名称和标识仅供你核对，模型按序号访问。</p>
    <section id="mailbox" aria-label="操作收件箱">${mailbox(data,model)}</section>
    <div class="spread"><span class="micro">请求最多保留 90 秒。操作返回后请核对原实验或文件进度。</span>
      ${link("queue/drafts","查看全部草稿","right")}</div>
    <details class="panel agent-builder" ${!model.total?"open":""}>
      <summary>为 Codex 准备单个实验的共享参数</summary>
      <div class="form-block" id="share-options">
        <p>仅生成受信终端的预览参数。查询包含实验状态、资源需求、产物和同步进度。不会开放文件名、原始日志或命令。</p>
        ${data.runs.length>0?html`<label>实验<select id="share-run">
          <option value="">选择要共享的本机记录</option>
          ${data.runs.map((r,i)=>html`<option value="${i}">${r.project} · ${r.group} · ${short(r.run,8)}</option>`)}
        </select></label>
        <div class="agent-picks">
          <label class="check"><input type="checkbox" id="share-metrics">已核验摘要分数</label>
          <label class="check"><input type="checkbox" id="share-log">仅数值日志</label>
          <label class="check"><input type="checkbox" id="share-prepare">最多八份冻结源码草稿</label>
          <label class="check"><input type="checkbox" id="share-request">最多八项待审请求</label>
        </div>
        <div id="share-snippet" aria-live="polite"></div>`:html`<p>本机尚无可共享的实验。</p>`}
        <p class="micro">在已选择控制根的 LabMoor 命令后追加参数。检查预览再原样追加 <code>--confirm</code> 和本机确认值。
          将生成的共享标识仅用于本机 <code>agent --live</code> 配置，不要粘贴到对话中。撤销无法收回已披露信息。</p>
      </div>
    </details>
  </div>`;
}

/** @param {Dashboard} data */
export function shareOptions(data) {
  const index=/** @type {HTMLSelectElement} */ (byId("share-run")).value;
  const run=index!=="" && data.runs[Number(index)]?.run;
  const box=byId("share-snippet");
  if (!run || !/^[a-f0-9-]{36}$/.test(run)) { mount(box,html``); return; }
  const parts=["research share --minutes 15 --run",run];
  for (const key of ["metrics","log","prepare","request"]) {
    if (/** @type {HTMLInputElement} */ (byId("share-"+key)).checked) {
      parts.push("--"+key);
      if (key==="log") parts.push(run);
    }
  }
  const value=parts.join(" ");
  mount(box,html`<pre class="code-block">${value}</pre>
    ${button("copy","复制预览参数","copy","small",value)}`);
}
