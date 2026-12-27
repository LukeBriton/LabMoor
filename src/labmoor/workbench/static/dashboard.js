import {
  budgetBytes, button, bytes, empty, explain, gpuName, hash, html, icon, link, mib, nodeName,
  note, observationError, pairRow, registrationTag, runState, runTable, short, status, time, zone
} from "./common.js";
import {recipes} from "./templates.js";

/** @param {Dashboard} data */
export function edition(data) {
  return data.compatibility.edition==="candidate"?"候选版":"开发版";
}

/** @param {NodeRow} node @param {boolean} [detail] */
function refresh(node,detail=false) {
  return button("refresh", detail ? "刷新节点与环境" : "刷新节点", "refresh", "subtle small",
    node.key, !node.configured, node.configured ? "连接节点并核验系统、GPU 和关联环境" :
    node.error?explain(node.error):"请先通过 CLI 关联节点");
}

/** @param {Card} card @param {boolean} fresh @param {boolean} [detail] */
function deviceRow(card,fresh,detail=false) {
  const free = card.free_mib;
  const total = card.total_mib;
  const known = free != null && total != null && total > 0;
  const fill = known ? free/total : 0;
  const model = card.model.replace(/^NVIDIA (GeForce )?/i,"");
  return html`<div class="device ${fresh?"":"past"}">
    <div class="spread">
      <strong title="${card.model}">${model}</strong><code title="UUID 指纹 ${card.key}">${gpuName(card)}</code>
    </div>
    ${known && html`<progress class="capacity ${fill < 0.2 && fresh ? "low":""}" max="100" value="${100*fill}"
      aria-label="已观测的空闲显存占比"></progress>`}
    <div class="spread micro nums"><span>${known ?
      html`<b>${(free/1024).toFixed(1)}</b> / ${(total/1024).toFixed(1)} GiB 空闲` : "显存未知"}</span>
      <span>利用率 ${card.utilization == null ? "—":card.utilization+"%"}</span></div>
    <div class="micro device-policy">${card.reserved==null?"预留未知":card.reserved?
      card.issues.includes("GPU_RESERVED")?"整卡预留待核对":"本控制器预留 "+mib(card.reserved_mib):"本机预留 0 MiB"}
      ${!fresh?" · 历史空闲量":card.available_mib!=null?" · 初筛可用 "+mib(card.available_mib):""}</div>
    ${detail && html`<div class="micro device-details">
      ${mib(free)} 空闲 · 驱动 ${card.driver || "未知"} · 物理 UUID 指纹 ${hash(card.key,12)}
    </div>`}
    ${card.issues.length>0 && html`<div class="micro card-issues">
      ${fresh?"暂不可选":"上次初筛"} · ${card.issues.map(explain).join("，")}</div>`}
  </div>`;
}

/** @param {NodeRow} n */
function noDevices(n) {
  const why=n.transport_after_failure?null:n.error || n.gpu_error;
  return html`<div class="no-devices ${why?"attention":""}">${icon(why?"warning":"chip",21)}
    <div><strong>${n.error?"节点观测不可用":"显卡信息未核实"}</strong>
      <p>${why?observationError(why):"尚未取得可用的设备观测。"}</p>
    </div></div>`;
}

/** @param {NodeRow} n */
function runner(n) {
  if (!n.runner && n.error) return html`<span class="muted">部署未核实</span>`;
  if (!n.runner) return html`<span class="muted">未部署</span>`;
  return n.runner.state==="VERIFIED" ?
    html`<span class="verified">${icon("shield",15)} ${n.runner.version} · 已登记</span>` : status(n.runner.state);
}

/** @param {TimeValue} value @param {string} asOf */
function age(value,asOf) {
  if (!value) return "时间未知";
  const seconds=Math.floor((Date.parse(asOf)-Date.parse(value))/1000);
  if (!Number.isFinite(seconds) || seconds<0) return "时间待核对";
  return seconds<120?seconds+" 秒前":seconds<3600?Math.floor(seconds/60)+" 分钟前":
    seconds<86400?Math.floor(seconds/3600)+" 小时前":Math.floor(seconds/86400)+" 天前";
}

/** @param {NodeRow} n */
function source(n) {
  return n.connection.mode==="native"?"原生 SSH":"外部覆盖网";
}

/** @param {NodeRow} n */
function nodeState(n) {
  if (n.error==="IDENTITY_UNVERIFIED") return status("UNCERTAIN","身份待核实");
  if (n.runner?.state==="DRIFT") return status("DRIFT","部署待核对");
  if (n.transport_after_failure) return status("STALE","硬件待刷新");
  if (n.state==="UNREACHABLE") return status(n.state,"硬件刷新失败");
  return n.error && n.state==="UNKNOWN"?status("UNKNOWN","不可用"):status(n.state);
}

/** @param {NodeRow} n */
function nextReview(n) {
  const item=n.readmission;
  if (!item) return html``;
  /** @type {Record<string,string>} */
  const reasons={
    SURVEY_STALE:"目录与系统观测已过期。核对站点维护信息后，审核并刷新节点和环境，再查看诊断。",
    SURVEY_REQUIRED:"需要在原登记下刷新完整观测。只刷新显卡不足以核对目录身份。",
    INPUT_REVIEW_REQUIRED:"原部署已登记环境、数据或别名。须另行核对输入绑定，不能直接继承或删除原登记。",
    DEPLOYMENT_BUSY:"存在在途或待核对的任务。请先核对原尝试。",
    INSTALL_UNCONFIRMED:"原安装结果不明。请核对安装证据，避免重复安装。",
    STORAGE_CHANGED:"存储的物理身份或权限变化超出挂载编号，需由站点核实。",
    MOUNT_CHAIN_CHANGED:"挂载关系发生变化，请核对原存储。",
    NODE_REVIEW_REQUIRED:"系统差异超出可复核的重启范围。请先联系站点核实。"
  };
  return html`<section class="readmit" aria-label="节点重接入">
    <div class="spread"><strong>节点重接入</strong><span class="micro">${item.version} · 独立目录</span></div>
    ${item.mount_id_changes>0 && html`<p>检测到 ${item.mount_id_changes} 层挂载编号变化。重启可能引起编号变化，需独立确认机器和原存储延续性。</p>`}
    ${item.eligible?html`<p>本机核对有效至 ${time(item.expires,true)}。在终端运行 <code>research readmission --host &lt;登记名&gt;</code> 复核摘要。</p>
      <p>${item.retry?"仅可核对先前新安装的握手。":"可另行审核安装到新目录。"}请先向站点核实维护原因、账号、权限与任务状态。新部署只供未来任务使用。</p>`:
      html`<p>${reasons[item.error || ""] || "当前证据不足。请从终端核对原登记、部署及站点维护情况。"} <code>${item.error}</code></p>`}
    ${!n.environments.length && html`<p class="micro">尚无训练环境登记。重接入后请登记并核对 PyTorch 环境及数据引用，再做 GPU 计划。</p>`}
  </section>`;
}

/** @param {NodeRow} n */
function capacityWarning(n) {
  const b=n.budget;
  if (!b || !b.base_shortfall_bytes) return html``;
  const balance=b.over_limit_bytes?"存储预算已超出 "+budgetBytes(b.over_limit_bytes):
    b.remaining?"存储预算仅余 "+budgetBytes(b.remaining,b.minimum_job_bytes):"存储预算已用完";
  return note(balance+"，再提交一项基础申请还差 "+budgetBytes(b.base_shortfall_bytes)+"。请核对留存和预算上限。",
    b.over_limit_bytes?"bad":"warn");
}

/** @param {NodeRow} n */
function scopeEvidence(n) {
  const names={BOOT_CHANGED:"启动身份变化",NODE_CHANGED:"系统身份变化",
    STORAGE_UNVERIFIED:"存储未核实",STORAGE_CHANGED:"存储绑定变化"};
  const check=n.inspection;
  const receipt=n.last_receipt;
  return html`<section class="panel pad recovery-levels" aria-label="分项核对">
    <h3>分项核对 <span class="micro">${zone()}</span></h3>
    <div class="evidence-grid">
      <div><span>独立系统巡检</span><strong>${check?check.outcome==="SYSTEM_OK"?"系统巡检通过":"未通过":"无匹配回执"}</strong>
        <span>${time(check?.at || null,true)}</span></div>
      <div><span>研究 SSH</span><strong>${n.connection.state==="OK"?"最近传输成功":n.connection.state==="FAILED"?"最近连接失败":"尚待核实"}</strong>
        <span>${time(n.connection.last_failed || n.connection.last_ok,true)}</span></div>
      <div><span>硬件与显卡</span><strong>${n.transport_after_failure?"硬件待刷新":n.state==="UNREACHABLE"?"上次刷新失败":
        n.state==="FRESH"?"近期观测":n.state==="STALE"?"观测已过期":"未知"}</strong>
        <span>${time(n.observed_at || n.failed_at,true)}</span></div>
      <div><span>原部署实验回执</span><strong>${receipt?link("detail/"+receipt.run+"/history",short(receipt.run)):"暂无匹配回执"}</strong>
        <span>${time(receipt?.at || null,true)}</span></div>
    </div>
    ${n.transport_after_failure && note("上次硬件刷新失败后已有研究传输成功。仍需单独刷新资源，才能判断当前容量。")}
    ${n.identity_changes.length>0 && note(
      n.identity_changes.map(k=>names[k]).join("、")+"。保留原部署与实验，先核对当前系统和目录身份。不要替换旧绑定或重新提交。","bad")}
    ${nextReview(n)}
    <p class="micro">系统巡检不含显卡与环境。传输成功不代表 Runner 已接受请求。回执只证明对应实验当次记录。</p>
  </section>`;
}

/** @param {Dashboard} data @param {NodeRow} n */
function historical(data,n) {
  const old=n.previous;
  const run=n.past_run;
  if (old) return html`<div class="historical"><strong>历史观测 · ${age(old.at,data.at)}</strong>
    <span>${old.cpu ?? "—"} 核 · ${mib(old.memory_mib)}</span>
    ${old.devices.map(g=>html`<span>${g.model} · ${mib(g.total_mib)} · 当时空闲 ${mib(g.free_mib)}</span>`)}
    <span>${n.transport_after_failure?"后续研究传输已成功，硬件仍待刷新。":"上次硬件刷新失败，不能据此放置。"}</span></div>`;
  if (!run) return noDevices(n);
  return html`<div class="historical"><div class="spread"><strong>历史配置</strong>
    ${link("detail/"+run.run+"/history","原实验","right","text-link small")}</div>
    <span>${run.devices?.map(g=>g.model+" · "+mib(g.total_mib)).join(" / ") || (run.model?run.model+" · "+mib(run.total_mib):"曾运行 CPU 任务")}</span>
    <span>${run.cpu ?? "—"} 核 · ${mib(run.memory_mib)} · ${age(run.at,data.at)}</span>
    <span>来自原放置记录，当前容量未知。</span></div>`;
}

/** @param {Dashboard} data @param {NodeRow} n */
function summary(data,n) {
  if (n.error==="IDENTITY_UNVERIFIED") {
    const count=data.runs.filter(r=>r.placement.host===n.key).length;
    return html`<article class="panel node-card paused-node">
      <div class="node-heading">
        <a href="#nodes/${n.key}" class="node-title">${icon("nodes",19)}${nodeName(data,n.key)}</a>
        ${status("UNCERTAIN","身份待核实")}
      </div>
      <div class="micro node-access">${source(n)} · 上次传输成功 ${time(n.connection.last_ok)}</div>
      <div class="device-list">${historical(data,n)}</div>
      <div class="spread node-runtime">
        <span>本机留存 ${count} 项实验</span>
        <a href="#nodes/${n.key}" class="text-link small">核对连接 ${icon("right",14)}</a>
      </div>
      <div class="node-foot"><span>${n.failed_at?html`研究连接失败于 ${time(n.failed_at)}`:
        "当前资源已隐藏"}</span>${refresh(n)}</div>
    </article>`;
  }
  return html`<article class="panel node-card">
    <div class="node-heading">
      <a href="#nodes/${n.key}" class="node-title">${icon("nodes",19)}${nodeName(data,n.key)}</a>
      ${nodeState(n)}
    </div>
    <div class="micro node-access">${source(n)} · 最近成功观测 ${n.last_success_at?age(n.last_success_at,data.at):"未知"}</div>
    <div class="hardware">
      <span>CPU <b>${n.cpu ?? "—"}</b> 核</span><span>内存 <b>${n.memory_mib==null?
        "—":(n.memory_mib/1024).toFixed(1)}</b> GiB</span>
    </div>
    <div class="device-list">
      ${n.cards.length ? n.cards.map(c=>deviceRow(c,n.state==="FRESH")):historical(data,n)}
    </div>
    ${capacityWarning(n)}
    <div class="spread node-runtime">${runner(n)}
      <a href="#nodes/${n.key}" class="text-link small">${!n.configured?"核对节点":
        n.budget?.held?n.budget.held+" 项预留":n.environments.length+" 个环境"} ${icon("right",14)}</a>
    </div>
    <div class="node-foot"><span>${n.transport_after_failure?html`传输成功 ${time(n.connection.last_ok)}`:
      n.failed_at?html`硬件刷新失败 ${time(n.failed_at)}`:
      n.observed_at?html`观测于 ${time(n.observed_at)}`:"尚未观测"}</span>
      ${refresh(n)}</div>
  </article>`;
}

/** @param {ConnectionRow} row */
function connectionRow(row) {
  const labels={OK:"上次传输成功",FAILED:"连续失败 "+row.failures+" 次",OTHER:"其他错误",
    NO_HISTORY:"暂无记录",UNVERIFIABLE:"记录待核对",INCOMPLETE:"缺少完成记录"};
  return html`<div class="connection-evidence">
    <div><b>节点 ${String(row.number).padStart(2,"0")}</b>
      <span class="sub">${row.mode==="native"?"原生 SSH":"外部覆盖网"}</span></div>
    <div class="connection-state">
      ${row.state==="FAILED"?status("UNCERTAIN",labels[row.state]):labels[row.state]}
      ${row.limited && html`<span class="sub">仅计窗口内</span>`}</div>
    <dl><dt>上次成功</dt><dd>${time(row.last_ok,true)}</dd></dl>
    <dl><dt>${row.limited?"窗口内首条失败请求":"首次失败请求"}</dt>
      <dd>${time(row.first_requested,true)}</dd></dl>
    <dl><dt>记录失败</dt><dd>${time(row.first_failed,true)}</dd></dl>
    ${row.failures>1 && html`<dl class="last-failure"><dt>最近失败</dt>
      <dd>${time(row.last_failed,true)}</dd></dl>`}
  </div>`;
}

/** @param {Dashboard} data @param {NodeRow} [node] */
function connections(data,node) {
  const c=data.connections;
  const rows=node?c.nodes.filter(r=>r.number===node.number):c.nodes;
  if(!rows.length) return html``;
  const paused=(node?[node]:data.nodes).every(n=>n.error==="IDENTITY_UNVERIFIED");
  return html`<details class="panel ssh-paths" ${paused?"open":""}>
    <summary>研究 SSH 记录 · ${zone()}
      <span>${c.external_only?"全部节点登记为外部覆盖网":
        `原生 SSH ${c.native} 台 · 外部覆盖网 ${c.external} 台`}</span>
    </summary>
    ${rows.map(connectionRow)}
    <p class="micro">按节点统计最近 ${c.window} 次研究连接，仅显示当前连续失败和此前一次成功。
      独立巡检另计。没有采样的时段无法确定断线时刻。登记方式不能证明当前可达或路径独立。</p>
  </details>`;
}

/** @param {Dashboard} data */
export function diagnostics(data) {
  const c=data.compatibility, research=c.research;
  return html`<div class="detail-grid">
    <section class="panel pad"><h3>本机控制端</h3><dl class="facts">
      ${pairRow("应用版本",edition(data)+" · "+c.package)}
      ${pairRow("工作台 / 控制器",c.workbench+" / "+c.controller)}
      ${pairRow("控制根指纹",data.controller_tag)}
      ${pairRow("账本格式","SQLite v"+c.ledger_schema+" · 不自动迁移")}
      ${pairRow("台账读取",time(data.at,true))}
      ${pairRow("实验与部署",data.runs.length+" 次实验 · "+data.fleet.registered+" 台登记节点")}
      ${pairRow("自动提交","关闭")}
      ${pairRow("本机整理",data.organization_available && data.sync_available?"可读取":"需自检")}
    </dl><div class="actions">${button("verify","核验台账与本机副本","shield","small")}
      ${button("help","升级与备份","help","subtle small","backup")}
      ${button("help","恢复与配置指南","help","subtle small")}</div></section>
    <section class="panel pad"><h3>连接与会话</h3>
      <p>页面只访问本机回环服务。读取台账、查看记录和自检均不会发起 SSH。
        远端操作需要逐项核对。回访不会恢复连续读取或重发请求。</p>
      <dl class="facts">${pairRow("当前时间显示",zone())}
        ${pairRow("快捷键","G 总览 · N 新建 · / 搜索实验 · Esc 关闭")}
        ${pairRow("关闭后返回","记住浏览器后，保留原终端。使用默认启动方式时，可再次双击原启动器。")}
        ${pairRow("返回原网址","在原交互终端按 O 并回车，用已记住的浏览器打开")}
        ${pairRow("重新配对","等操作结束，按 R 并回车。旧页、回访设置与待确认的工作台审批将失效")}
      </dl>
      ${link("nodes","逐节点核对","nodes")}</section>
    </div>
    <details class="panel asset-help">
      <summary>本机支持的协议与传输上限</summary>
      <dl class="facts">
        ${pairRow("Runner",c.runners.join(" · "))}
        ${pairRow("研究协议","v"+research.protocol+" · 单进程 CPU 或同机最多 "+research.gpu_per_run+" 张卡")}
        ${pairRow("当前主存上限",mib(research.limits.memory_mib))}
        ${pairRow("GPU 利用率上限",research.limits.gpu_utilization+"% · 已核实共享 "+research.limits.shared_utilization+"%")}
        ${pairRow("每台目录与环境",research.limits.resources+" 个模型与数据集目录 · "+research.limits.environments+" 个环境")}
        ${pairRow("单次运行",research.max_seconds===null?"research-3.3 默认不限时，可指定秒数":research.max_seconds+" 秒以内")}
        ${pairRow("源码快照",bytes(research.source_bytes))}
        ${pairRow("单路日志",mib(research.limits.log_mib)+" · 每轮 "+bytes(research.read_bytes))}
        ${pairRow("普通产物合计",mib(research.limits.artifact_mib))}
        ${pairRow("单个大文件",research.object_protocol+" · "+bytes(research.object_bytes))}
        ${pairRow("每次审批",research.ranges_per_review+" 段以内 · 每段 "+bytes(research.range_bytes))}
      </dl>
      <p>这里只列出本机软件的能力。使用前仍须核对原节点、Runner 身份和每次授权范围。
        各版本独立安装，切换工作台前请确认控制根指纹。不要用旧备份覆盖活动台账。</p>
    </details>
    <section class="section"><header class="section-heading"><h2>连接证据</h2>
      <span class="micro">连接成功只证明对应传输，不能替代当前身份与 Runner 核验</span></header>
      ${connections(data)}
      <p class="micro">下表列出原有路线。已获站点许可的独立路线在
        ${link("runs","实验记录")} 的「配置与证据」中逐项核对，不会自动切换。</p>
      <div class="panel"><div class="table-wrap"><table class="resource-table">
      <thead><tr><th>节点</th><th>通道依赖</th><th>信任与观测</th><th>最近传输成功</th><th>部署记录</th></tr></thead>
      <tbody>${data.nodes.map(n=>html`<tr>
        <td data-name="节点">${link("nodes/"+n.key,nodeName(data,n.key))}</td><td data-name="依赖">${source(n)}</td>
        <td data-name="状态">${nodeState(n)}</td><td data-name="传输成功">${time(n.connection.last_ok,true)}</td>
        <td data-name="部署">${runner(n)}
          ${n.last_receipt && html`<span class="sub">实验回执 ${time(n.last_receipt.at,true)}</span>`}
        </td></tr>`)}</tbody></table></div></div>
    </section>`;
}

/** @param {Dashboard} data */
export function dashboard(data) {
  const c=data.counts;
  /** @type {[string,number,string,string,string][]} */
  const stats=[
    ["运行中",c.running,"pulse","blue","running"],["等待中",c.waiting,"clock","muted","plans"],
    ["已完成",c.completed,"check","good","completed"],["失败",c.failed,"close","bad","failed"],
    ["待核对",c.uncertain,"warning","warn","uncertain"],["启动中",c.starting,"run","blue","starting"]
  ];
  return html`
    <section aria-label="实验状态" class="stats panel">
      ${stats.map(([label,count,glyph,tone,key])=>html`<a href="#runs/${key}" class="stat">
        <span class="stat-label"><span class="stat-icon ${tone}">${icon(glyph,16)}</span>${label}</span>
        <strong>${count}</strong></a>`)}
    </section>
    <div class="summary-links"><a href="#queue">${icon("list")}待确认 <b>${data.queue.ready}</b> · 未提交 <b>${data.queue.active}</b></a>
      <a href="#results/verified">${icon("check")}核验副本 <b>${data.sync.verified} / ${data.sync.total}</b></a>
      <a href="#sync/pending">${icon("down")}未完整取回 <b>${data.sync.pending+data.sync.indexed}</b> · 其中部分取回 <b>${data.sync.partial}</b></a>
      <a href="#results/checkpoint">仅检查点索引 <b>${data.sync.indexed}</b></a>
      <a href="#sync/issue">不可用 <b>${data.sync.unavailable}</b> ${icon("right",14)}</a></div>
    ${(!data.organization_available || !data.sync_available) && note("部分本机整理记录无法核验。请运行本机自检，原实验仍可查看。","warn")}
    ${c.uncertain>0 && html`<a class="attention-bar" href="#runs/uncertain">${icon("warning")}
        ${c.uncertain} 项实验需要在原节点核对状态 <span>查看记录 ${icon("right",15)}</span></a>`}
    ${data.imports.length>0 && html`<a class="attention-bar" href="#projects">${icon("source")}
        ${data.imports.length} 份本机配置待核对 <span>查看申请 ${icon("right",15)}</span></a>`}
    ${data.queue.active>0 && html`<a class="attention-bar" href="#runs/plans">${icon("flask")}
        ${data.queue.local} 草稿 · ${data.queue.ready} 就绪 · ${data.queue.waiting} 等待 · ${data.queue.blocked} 阻塞
        <span>核对计划 ${icon("right",15)}</span></a>`}
    <section class="section">
      <header class="section-heading"><div><h2>节点资源</h2>
        <span class="micro">已登记 ${data.fleet.registered} / ${data.nodes.length} · 硬件观测有效 ${data.fleet.observed} ·
          过期 ${data.fleet.stale} · 上次刷新失败 ${data.fleet.unreachable} · 身份待核实 ${data.fleet.isolated} · 未知 ${data.fleet.unknown}</span>
      </div><div class="actions">
        ${data.nodes.filter(n=>n.configured).length>1 &&
          button("observe-set","多节点刷新","refresh","small")}
        ${link("nodes","节点与环境","nodes")}</div></header>
      ${data.nodes.length ? html`<div class="node-grid">${data.nodes.map(n=>summary(data,n))}</div>`:
        html`<div class="panel">${empty("尚未配置研究节点","使用本机 CLI 登记主机与已批准的环境。","nodes")}
          ${button("help","查看接入步骤","help","center")}</div>`}
      ${connections(data)}
    </section>
    <section class="section">
      <header class="section-heading"><div><h2>近期实验</h2>
        <span class="micro">共 ${data.runs.length} 项</span></div>
        <div class="actions">${button("verify","本机自检","shield","small")}
        ${link("runs","全部实验","list")}</div></header>
      <div class="panel">${runTable(data,data.runs.slice(0,6))}</div>
    </section>`;
}

/** @param {EnvironmentRow} env @param {boolean} current */
function environment(env,current) {
  const verified=env.runtime;
  return html`<tr>
    <td><strong>${env.name}</strong><span class="sub">${env.kind || "已关联"}</span></td>
    <td>${env.python || "—"}<span class="sub">Torch ${env.torch || "—"}</span></td>
    <td>${env.error?html`<span class="danger-text">${explain(env.error)}</span>`:
      env.drift?status("DRIFT","指纹变化"):
      env.fingerprint?status(current?"FRESH":"STALE",current?"静态已核验":"静态已过期"):
      status("NEVER_OBSERVED","待核验")}
      <span class="sub">${env.packages==null?"":env.packages+" 个包记录"}</span></td>
    <td>${verified?html`<div>Python ${verified.python} · ${verified.checked?"CUDA "+(verified.cuda || "版本未知"):"CPU"}</div>
      <span class="sub">${time(verified.at,true)}</span>
      ${link("detail/"+verified.run+"/history",verified.released?"放行记录":"尚无放行记录","right","text-link small")}`:
      html`<span class="muted">尚无启动证据</span>`}</td>
    <td>${env.cooperative?"指定前缀协作信任":"严格模式"}
      ${env.shared!=null && html`<span class="sub">${env.shared} 级共享可写</span>`}</td>
    <td>${hash(env.fingerprint)}</td>
  </tr>`;
}

/** @param {NodeRow} n */
function storage(n) {
  const s=n.storage;
  if (!s || s.error!==null) return html`<section class="panel pad root-status" aria-label="受管根目录">
    <div class="spread"><h3>受管根目录</h3><span class="micro">空间与权限未核实</span></div>
    <p class="micro">${s?.error?explain(s.error):"可通过「刷新节点与环境」核对空间、所有权与共享权限。"}</p>
  </section>`;
  const issues=[];
  if (!s.filesystem) issues.push("挂载类型不在本地文件系统允许列表");
  if (!s.owner || !s.writable || s.readonly) issues.push("请复核所有权与写入权限");
  if (s.other_owners) issues.push("目录链中有 "+s.other_owners+" 级属于其他账号");
  if (s.acl_levels) issues.push("有 "+s.acl_levels+" 级存在扩展 ACL，需复核");
  if (s.unrestricted) issues.push("含根目录在内有 "+s.unrestricted+" 级对其他用户开放写入且未设置粘滞位");
  if (s.shared_ancestors || s.group_write || s.other_write)
    issues.push("共享权限存在替换风险，须单独审核");
  const mode=s.other_write?"其他用户可写":s.group_write?"同组可写":"无共享写位";
  const mount=s.readonly===null?"挂载标志未知":s.readonly?"只读挂载":"读写挂载";
  return html`<section class="panel pad root-status" aria-label="受管根目录">
    <div class="spread"><h3>受管根目录</h3>
      <span class="micro">${status(n.survey_fresh?"FRESH":"STALE", n.survey_fresh?"观测有效":"观测已过期")}
        ${time(n.survey_at,true)}</span></div>
    <div class="budget-grid">
      <div><span>文件系统可用空间</span><strong>${bytes(s.free_bytes)} · ${s.filesystem || "未核实"}</strong></div>
      <div><span>账号与访问</span><strong>${s.owner?"本人所有":"非本人所有"} · ${s.writable?"可写":"不可写"}</strong></div>
      <div><span>根目录权限位</span><strong>${mode}${s.sticky?" · 粘滞位":""}</strong></div>
      <div><span>祖先目录</span><strong>${s.shared_ancestors} 级共享可写</strong></div>
    </div>
    <p class="micro">${mount}${s.noexec?" · 禁止直接执行":""} · ${s.acl_levels?"检测到扩展 ACL":"未检测到扩展 ACL"}。
      空间是观测时的文件系统余量，不保证账号配额或实验额度。</p>
    ${issues.length>0 && note(issues.join("。")+"。","warn")}
  </section>`;
}

/** @param {StorageBreakdown} parts */
function storageCharges(parts) {
  /** @param {string} title @param {StorageCharge} cost */
  const row=(title,cost)=>pairRow(title,html`
    <span class="micro">${[cost.attempts?cost.attempts+" 项作业":null,
      cost.deployments?cost.deployments+" 个部署":null].filter(Boolean).join(" · ")}</span>
    <strong>${bytes(cost.bytes)}</strong>`);
  return html`<details class="storage-charges">
    <summary>存储占用明细${parts.fallback.deployments>0 && html`
      <span>复测失败 · 保守计入 ${bytes(parts.fallback.bytes)}</span>`}</summary>
    <dl class="facts">
      ${row("在途与未决",parts.pending)}
      ${row("未受理保留",parts.reconciled)}
      ${row("其他终态估算",parts.estimated)}
      ${row("未核算部署费",parts.installations)}
      ${row("已核算留存",parts.measured)}
      ${row("复测失败保留",parts.fallback)}
    </dl>
    <p class="micro">未受理作业只保留源码和元数据费用。留存按部署整批核算，包含部署费。
      ${parts.fallback.deployments>0?"复测失败时，按上次核算与原估算中较大的值计入。":""}
      累计原始声明仅供对照，不重复计入。</p>
  </details>`;
}

/** @param {Dashboard} data @param {NodeRow} n */
function budget(data,n) {
  if (!n.runner) return null;
  const b=n.budget;
  if (!b) return note("本机预算记录不可用。请先核对本机部署与队列。","warn");
  const sources={default:"默认值",configured:"本入口设置",related:"关联入口的较低上限"};
  const reasons={host:"同节点",group:"同一资源组",boot:"同一启动身份",legacy:"旧地址待核对"};
  const runs=new Map(data.runs.map(r=>[r.run,r]));
  return html`<section class="panel pad budget" aria-label="本机资源预留">
    <div class="spread"><h3>协作预留与存储预算</h3><span class="micro">已计入 ${b.held} 项预留${b.legacy?"，含原队列 "+b.legacy+" 项":""}</span></div>
    <div class="budget-grid">
      <div><span>本节点 CPU 与内存</span><strong>${b.cpu} 核 · ${mib(b.memory_mib)}</strong></div>
      <div><span>本节点 GPU 预留</span><strong>${b.reservations.reduce((sum,r)=>sum+r.gpu_count,0)} 项</strong></div>
      <div><span>全部节点 GPU 实验</span><strong>${b.gpu_total} 项</strong></div>
      <div><span>单项 CPU 申请</span><strong>${n.runner.max_cpu==null?"待核对":n.runner.max_cpu<data.compatibility.research.max_cpu?
        "最多 "+n.runner.max_cpu+" 核":"按可用核数"}</strong></div>
    </div>
    ${b.reservations.length>0 && html`<details class="reservations" open>
      <summary>预留来源 · 跨项目合计</summary>
      <ul>${b.reservations.map(row=>{
        const run=row.run && runs.get(row.run);
        return html`<li><div>${run?html`
          ${link("detail/"+run.run,run.project+" · "+short(run.run,8),"flask")}
          ${registrationTag(data,run.project_scope)}${runState(run)}`:"旧队列或来源待核对"}
          <span class="micro">${reasons[row.match]}</span>
          ${row.run && link("recovery/"+row.run,"核对预留")}</div>
          <span>${row.cpu} 核 · ${mib(row.memory_mib)} · GPU × ${row.gpu_count}</span></li>`;
      })}</ul>
      <p class="micro">节点别名可能共享同一笔预留。连接中断时，先从原实验核对状态。
        ${link("recovery","全部研究预留")}</p>
    </details>`}
    <p class="micro">research-3.3 及以上允许多个任务按显存预算共用同一卡。初筛可用量取实测空闲与剩余预算中较小的值。</p>
    <div class="spread allowance"><label for="declarations">存储预算占用 ${budgetBytes(b.storage,b.limit)} / ${bytes(b.limit)}</label>
      <strong>剩余 ${budgetBytes(b.remaining,b.minimum_job_bytes)}</strong></div>
    <progress id="declarations" class="capacity${b.base_shortfall_bytes?" low":""}"
      value="${typeof b.storage==="string"?b.limit:Math.min(b.storage,b.limit)}" max="${b.limit}"></progress>
    ${capacityWarning(n)}
    <div class="budget-grid">
      <div><span>上限来源</span><strong>${sources[b.limit_source]}</strong></div>
      <div><span>单项基础申请</span><strong>${budgetBytes(b.minimum_job_bytes)}</strong></div>
      <div><span>在途存储预留</span><strong>${bytes(b.pending_bytes)}</strong></div>
      <div><span>累计原始声明</span><strong>${bytes(b.declared)}</strong></div>
    </div>
    ${storageCharges(b.breakdown)}
    <p class="micro">具体实验以计划申请量为准。调整本机预算请用 research storage-budget。
      磁盘空闲量、账号配额和显存另计。</p>
  </section>`;
}

/** @param {NodeRow} n */
function retention(n) {
  if (!n.runner) return null;
  const scope=n.measurement;
  const blocked=!scope?"核算范围尚未核实，请先核对原部署和本机台账。":
    scope.blocked?explain(scope.blocked):n.runner.state!=="VERIFIED"?"当前部署尚未核验。":"";
  const row=n.retention;
  const recorded=row?.state==="legacy" || row?.state==="measured" ? row.totals : null;
  const totals=recorded?.groups ? recorded : null;
  const stamp=!row?"暂无可核实的统计":row.state==="failed"?"最近尝试":row.state==="legacy"?"旧版统计":
    totals?"核算于":"记录待核对";
  const error=row?.state==="failed" ? row.error : null;
  const failure=error && explain(error)!==error ? error+" · "+explain(error) : error;
  /** @type {Record<string,string>} */
  const titles={runner:"Runner",metadata:"回执与目录",logs:"实验日志",source:"源码快照",output:"产物与检查点",scratch:"临时目录与缓存"};
  return html`<section class="section retention" aria-label="受管目录占用"><header class="section-heading"><div><h2>受管目录占用</h2>
    ${scope && html`<span class="micro">当前部署 · 终态 ${scope.attempts} / ${scope.limit} 项 · 在途 ${scope.pending} 项</span>`}</div>
    ${button("measure","核算留存占用","box","subtle small",n.key,!!blocked,blocked || "预览核算范围")}</header>
    ${blocked && note(blocked,"warn")}
    <p class="micro">${stamp} ${row && time(row.at,true)}
      ${row?.state==="legacy" && html`${recorded && !totals && html` · ${recorded.attempts} 次实验`} · 仅供参考，不抵扣存储预算`}</p>
    ${row?.state==="failed" && note(failure?"核算失败 · "+failure:"核算失败","warn")}
    ${totals && html`<div class="panel"><div class="table-wrap">
       <table><thead><tr><th>内容</th><th>文件</th><th>目录</th><th>文件大小</th><th>占用块</th></tr></thead><tbody>
       ${Object.entries(totals.groups).map(([key,g])=>html`<tr><td>${titles[key]}</td><td>${g.files}</td>
          <td>${g.directories}</td><td>${bytes(g.logical)}</td><td>${bytes(g.allocated)}</td></tr>`)}
       <tr><td><strong>合计 · ${totals.attempts} 次实验</strong></td><td>${totals.files}</td>
         <td>${totals.directories}</td><td>${bytes(totals.logical)}</td><td>${bytes(totals.allocated)}</td></tr>
       </tbody></table></div></div>`}
    <p class="micro">本机预览只列当前部署。批准后才连接节点，核验终态回执并更新存储预算，不删除文件。占用块包含目录，不含关联数据集和环境。留存量无法推算运行峰值。</p>
  </section>`;
}

/** @param {NodeRow} n */
function declarations(n) {
  const r=n.registration;
  if (!r) return note("无法核对原登记，请在本机检查登记摘要与审计记录。","warning");
  return html`<section class="panel pad section" aria-label="离线登记">
    <div class="spread"><h3>本机登记</h3><span class="micro">登记于 ${time(r.at,true)}</span></div>
    <dl class="facts">
      ${pairRow("关联环境",r.environments.map(e=>e.name+" · "+e.python+(e.cooperative?" · 协作":" · 严格")).join("，") || "无可显示登记")}
      ${pairRow("资源目录",r.resources.join("，") || "无可显示登记")}
      ${pairRow("路径核对",r.aliases+" 条固定映射 · "+r.catalog+" 个清单目录")}
    </dl>
    <p class="micro">这些名称来自本机登记。前缀和目录当前能否访问、内容是否变化，需恢复身份后另行核对。</p>
  </section>`;
}

/** @param {NodeRow} n */
function launchHistory(n) {
  if (!n.history.length) return "";
  return html`<section class="section" aria-label="历史启动回执">
    <header class="section-heading"><div><h2>历史启动回执</h2>
      <span class="micro">仅供离线核对</span></div></header>
    <div class="panel"><div class="table-wrap"><table class="launch-records">
      <thead><tr><th>原环境与指纹</th><th>当时的运行时</th><th>核验时间</th>
        <th>入口放行时间</th><th>部署摘要</th><th>原实验</th></tr></thead>
      <tbody>${n.history.map(r=>html`<tr>
        <td data-name="原环境"><strong>${r.environment || "系统 Python"}</strong>
          ${r.fingerprint && html`<span class="sub">${hash(r.fingerprint)}</span>`}</td>
        <td data-name="运行时">Python ${r.python} · ${r.gpu?"CUDA "+(r.cuda || "版本未知"):"CPU"}
          ${r.torch && html`<span class="sub">Torch ${r.torch}</span>`}</td>
        <td data-name="核验时间">${time(r.ready_at,true)}</td>
        <td data-name="入口放行">${r.started_at?time(r.started_at,true):"尚无放行记录"}</td>
        <td data-name="部署摘要">${hash(r.deployment)}</td>
        <td data-name="原实验">${link("detail/"+r.run+"/history","执行记录","right","text-link small")}</td>
      </tr>`)}</tbody></table></div>
      <p class="micro history-note">按原部署、环境指纹和 CPU 或 GPU 模式各取最近一次核验，最多显示八项。回执只说明实验启动时的情况，当前节点、环境和设备仍待核对。</p>
    </div>
  </section>`;
}

/** @param {Dashboard} data @param {string} key */
export function nodes(data,key) {
  const n=key?data.nodes.find(h=>h.key===key):data.nodes[0];
  if (!n && key) return html`<section class="panel">${empty("找不到原节点",
    "请核对控制端和原库存。无法使用其他节点恢复这次实验。","warning")}
    ${link("nodes","查看节点列表","nodes")}</section>`;
  if (!n) return html`<section class="panel">${empty("还没有节点","请在本机登记已有主机。","nodes")}
    ${button("help","查看步骤","help","center")}</section>`;
  return html`<nav class="switches" aria-label="节点选择">${data.nodes.map(row=>html`
    <a class="switch ${row.key===n.key?"active":""}" href="#nodes/${row.key}"
       aria-current="${row.key===n.key?"page":"false"}">${nodeName(data,row.key)}${nodeState(row)}</a>`)}
  </nav>
  ${pending(data,n.key)}
  <div class="section-heading node-page"><div><h2>${nodeName(data,n.key)}</h2>${nodeState(n)}
    <span class="micro">${n.error==="IDENTITY_UNVERIFIED"?
      n.failed_at?html`研究连接失败于 ${time(n.failed_at,true)}`:"当前观测已隐藏":
      html`系统观测 ${time(n.observed_at,true)}`}</span></div>
    <div class="actions">
      ${button("observe","仅刷新硬件","pulse","",n.key,!n.configured)}
      ${refresh(n,true)}
    </div></div>
  ${n.configured && scopeEvidence(n)}
  ${n.error && !n.transport_after_failure && note(observationError(n.error),"bad")}
  ${(n.previous || n.past_run) && historical(data,n)}
  ${connections(data,n)}
  ${n.error==="IDENTITY_UNVERIFIED" && html`<section class="panel pad trust-guide">
    <h3>恢复原节点的连接</h3>
    <ol>
      <li>保留原 Run、Attempt 和预留。私下核对网络、主机公钥与原账号，不能删除隔离记录或替换绑定。</li>
      <li>在本机终端检查对应的巡检许可。直接连接只有在另获批准、原节点 <code>doctor --host HOST_ID --refresh</code> 成功后才能解除隔离。受管通道须走原通道复核。</li>
      <li>重读本机记录，然后在原实验详情核对状态。恢复后仍要单独确认取回文件。</li>
    </ol>
    <p class="micro">具体命令见工作台指南「SSH 身份待核实」。请勿使用新实验测试恢复。</p>
  </section>`}
  ${n.error==="IDENTITY_UNVERIFIED" && declarations(n)}
  ${n.error==="IDENTITY_UNVERIFIED" && launchHistory(n)}
  ${n.state==="STALE" && note("硬件观测已超过 120 秒，仅供回看。提交前需重新观测。","warn")}
  ${!n.configured && n.error && n.error!=="ASSOCIATION_MISSING"?
  html`<section class="section">
    <header class="section-heading"><div><h2>原节点的实验</h2>
      <span class="micro">仅显示本机留存记录</span></div>${link("runs","全部实验","list")}</header>
    <div class="panel">${runTable(data,data.runs.filter(row=>row.placement.host===n.key).slice(0,6))}</div>
  </section>`:hardware(data,n)}`;
}

/** @param {Dashboard} data @param {NodeRow} n */
function hardware(data,n) {
  return html`<div class="hardware-grid">
    <section class="panel pad"><h3>硬件与 Runner</h3>
      <dl class="facts">
        ${pairRow("逻辑 CPU",n.cpu==null?"—":n.cpu+" 核")}
        ${pairRow("主机总内存",mib(n.memory_mib))}
        ${pairRow("驱动 CUDA 能力",n.driver_cuda || "未核实")}
        ${pairRow("部署记录",runner(n))}
        ${n.runner && [
          pairRow("版本",n.runner.version),pairRow("归档 SHA-256",hash(n.runner.sha256)),
          pairRow("运行时限",n.runner.max_seconds==null?"可不限时":"1 至 "+n.runner.max_seconds+" 秒"),
          pairRow("安装时间",time(n.runner.verified_at)),pairRow("存储策略",n.runner.cooperative?"单独批准共享祖先":"严格模式")
        ]}
      </dl>
    </section>
    <section class="panel pad"><h3>物理显卡 <span class="micro">UUID 尾号与指纹</span></h3>
      ${n.cards.length?n.cards.map(c=>deviceRow(c,n.state==="FRESH",true)):noDevices(n)}
      <p class="micro">驱动能力和显存余量为观测值。放行前会再次核对设备占用和真实 CUDA 上下文。</p>
    </section>
  </div>
  ${storage(n)}
  ${budget(data,n)}
  <section class="section"><header class="section-heading"><div><h2>既有环境</h2>
    <span class="micro">元数据 ${time(n.survey_at,true)}</span></div>
    ${button("help","关联环境","help","subtle","environment")}</header>
    ${n.survey_error && note(observationError(n.survey_error),"warn")}
    <div class="panel">${n.environments.length ? html`<div class="table-wrap">
      <table><thead><tr><th>名称</th><th>Python / Torch</th><th>静态检查</th><th>最近运行时核验</th>
      <th>信任范围</th><th>环境指纹</th></tr></thead>
      <tbody>${n.environments.map(env=>environment(env,n.survey_fresh))}</tbody>
      </table></div>`:empty("尚未关联可展示的环境","通过私有配置绑定现有 Python 或 Conda 前缀。","box")}
    </div>
  </section>
  ${retention(n)}
  <section class="section"><header class="section-heading"><div><h2>远端输入</h2>
    <span class="micro">使用已核验路径的本机别名</span></div></header>
    <div class="panel">${n.resources.length ? html`<ul class="resource-list">
      ${n.resources.map(r=>html`<li>${icon("source")}<strong>${r.name}</strong>
      ${r.error?explain(r.error):r.observed?status(n.survey_fresh?"FRESH":"STALE",n.survey_fresh?"路径已核验":"观测过期"):status("NEVER_OBSERVED")}
      </li>`)}</ul>`:empty("尚无远端输入","在节点配置中关联数据或模型所在的核准目录。","source")}
    </div>
  </section>`;
}

/** @param {Dashboard} data @param {string} [host] */
function pending(data,host="") {
  const items=data.imports.filter(r=>!host || r.host===host);
  if (!items.length) return "";
  return html`<section class="pending"><header class="section-heading">
    <div><h2>待确认配置</h2><span class="micro">由本机 CLI 发起 · 仅保存本机关联</span></div></header>
    <div class="panel">${items.map(r=>html`<article class="registration">
      <div><h3>${r.replaces?"更新":"新增"} · ${r.host===null?"项目 "+r.project:nodeName(data,r.host)+" 配置"}</h3>
      <span class="micro">${r.host===null?r.files+" 个文件 · "+bytes(r.bytes):
        r.environments+" 个环境 · "+r.resources+" 项资源"} · 有效至 ${time(r.expires,true)}</span></div>
      <div class="actions">${hash(r.confirm)}
      ${button("decline-registration","撤回","","small",r.id)}
      ${button("check-registration","核对配置","right","small primary",r.id)}</div>
    </article>`)}</div></section>`;
}

/** @param {ProjectGroup} group */
function projectLinks(group) {
  const scope=group.project_scope;
  const s=group.sync;
  return html`<div class="project-activity">
    <div class="spread">
      <strong>${group.runs} 次实验 · ${group.held} 项预留</strong>
      ${group.needs_check>0 && status("UNCERTAIN",group.needs_check+" 项待核对")}
    </div>
    <span class="micro">文件核验 ${s.verified} / ${s.total} · 待取回 ${s.pending+s.indexed}
      ${s.unavailable>0 && " · 不可用 "+s.unavailable}${s.saved>0 && " · 本机待办 "+s.saved}</span>
    <div class="actions">
      ${button("project-runs","实验记录","list","small",scope)}
      ${button("project-sync","同步中心","down","small",scope)}
      ${button("project-results","结果与检查点","box","small",scope)}
    </div>
  </div>`;
}

/** @param {Dashboard} data */
export function projects(data) {
  const groups=new Map(data.project_groups.map(g=>[g.project_scope,g]));
  const past=data.project_groups.filter(g=>!g.current);
  const unknown=data.runs.filter(r=>!r.project_scope).length;
  const runs=new Map(data.runs.map(r=>[r.run,r]));
  return html`${pending(data)}<header class="section-heading"><div><h2>本地项目</h2>
    <span class="micro">${data.projects.length} 个当前来源 · ${past.length} 份历史登记</span></div>
    ${button("help","登记项目","plus","","project")}</header>
    <div class="project-grid">${data.projects.map(p=>{
      const group=p.project_scope?groups.get(p.project_scope):null;
      const last=group?.latest?runs.get(group.latest):null;
      return html`<article class="panel pad project-card">
        <div class="spread"><h3>${icon("source",20)}${p.name}</h3>
          ${button("new-project","新建实验","plus","small",p.name)}</div>
        <dl class="facts">${pairRow("登记标识",hash(p.project_scope))}
        ${pairRow("最近实验",last?link("detail/"+last.run,short(last.run)):"—")}
        ${pairRow("上次快照",hash(last?.snapshot))}</dl>
        ${!group?note("登记审计与当前来源不一致，暂不归入历史实验。请核对本机登记。","warn"):
          group.runs?projectLinks(group):html`<p class="micro">此登记尚无实验</p>`}
        <details><summary>已登记文件 · ${p.files.length} 个</summary>
          <dl class="facts">${pairRow("本地关联指纹",hash(p.key))}</dl>
          <ul class="files">${p.files.map(f=>html`<li><code>${f}</code></li>`)}</ul></details>
        <div class="actions">${button("working","核对当前文件","source","small",p.name)}
          <span class="micro">${last?"与最近实验对照":"读取本机登记清单"}</span></div>
      </article>`;
    })}</div>
    ${!data.projects.length && empty("没有已登记的项目","请在本地 CLI 登记明确选择的文件。","source")}
    ${past.length>0 && html`<section class="section past-projects">
      <header class="section-heading"><div><h2>历史登记</h2>
        <span class="micro">项目位置或允许文件已变更。以下实验仍对应当时的来源。</span></div></header>
      <div class="project-grid">${past.map(g=>html`<article class="panel pad project-card">
        <div class="spread"><h3>${icon("clock",18)}${g.name}</h3>${hash(g.project_scope)}</div>
        ${projectLinks(g)}
      </article>`)}</div>
    </section>`}
    ${unknown>0 && note("另有 "+unknown+" 次实验无法确认登记归属，请在全部实验记录中按 Run 核对。","warn")}
    ${recipes(data)}
    <section class="section">
      ${note("项目位置仅保存在控制端。预览会重新读取所选文件，提交时核对并冻结快照，运行中的源码不会随本地修改而变化。")}
      <p class="micro">单快照最多 256 个文本文件，每个不超过 ${bytes(2*1024**2)}，合计不超过 ${bytes(8*1024**2)}。数据和模型通过远端输入引用。</p>
    </section>`;
}
