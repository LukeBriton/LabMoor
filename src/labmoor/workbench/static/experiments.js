import {
  button, bytes, elapsed, explain, gpuName, hash, html, icon, link, localRefusal, mib, nodeName, runtimeLimit,
  note, option, pairRow, placement, projectOptions, registrationTag, runState, runTable, short, stamp, status, time, transferBytes, zone
} from "./common.js";
import {charts} from "./charts.js";
import {tray} from "./compare.js";
import {trainingPanel,experimentLabel} from "./training.js";
import {matrix,overviewMetrics,progress,samples} from "./metrics.js";
import {choices} from "./compose.js";
import {analysisProgress,needsText,objectButtons} from "./library.js";
import {ancestry,variantTag} from "./templates.js";

/** @param {string} value */
export function filters(value="") {
  return {query:"",status:["plans","drafts"].includes(value)?"":value,group:"",host:"",
    project:"",environment:"",tag:"",after:"",before:"",archive:""};
}

/** @param {RunRow} r @param {string} key */
function matches(r,key) {
  const uncertain=r.needs_check;
  switch(key) {
    case "running":return r.execution==="RUNNING" && !uncertain;
    case "starting":return r.execution==="STARTING" && !uncertain;
    case "uncertain":return uncertain;
    case "completed":return r.execution==="SUCCEEDED";
    case "failed":return ["FAILED","REJECTED"].includes(r.execution);
    case "cancelled":return r.execution==="CANCELLED";
    case "unsent":return r.execution==="NOT_SENT";
    default:return true;
  }
}

/** @param {Dashboard} data @param {Filters} filter @param {string[]} selected */
export function filtered(data,filter,selected) {
  const query=filter.query.toLowerCase().trim();
  const rows=data.runs.filter(r=>matches(r,filter.status)
    && (!filter.host || r.placement.host===filter.host)
    && (!filter.group || r.group===filter.group)
    && (!filter.project || r.project_scope===filter.project)
    && (!filter.environment || (r.environment || "系统 Python")===filter.environment)
    && (!filter.tag || r.organization.tags.includes(filter.tag))
    && (!filter.archive || r.organization.archived===(filter.archive==="archived"))
    && (!filter.after || stamp(r.created_at,true).slice(0,10)>=filter.after)
    && (!filter.before || stamp(r.created_at,true).slice(0,10)<=filter.before)
    && [r.run,r.attempt,r.project,r.group,r.environment || "",r.snapshot,r.organization.note,
      r.context.description,r.context.dataset_label,...r.context.datasets,r.context.entry,...r.organization.tags].join(" ").toLowerCase().includes(query));
  if (filter.after && filter.before && filter.before<filter.after) return note("结束日期早于开始日期，请调整范围。","warn");
  return html`<div class="filtered-count micro" role="status">匹配 ${rows.length} / ${data.runs.length} 项</div>
    ${runTable(data,rows,true,selected)}`;
}

/** @param {Dashboard} data @param {Plan} p */
function queueItem(data,p) {
  const aged=p.ready && !p.can_launch;
  return html`<li class="queue-item">
    <div class="spread"><div class="inline">
      ${p.local_source?status("DRAFT","离线草稿"):status(p.expired?"EXPIRED":p.review_error?"RECHECK":aged?"STALE":p.ready?"READY":p.choices[0].status)}
      <strong>${p.settings?.project || "受保护项目"}</strong><code>${short(p.id)}</code>
      <span>${p.placement?placement(data,p.placement):p.local_source?"未评估放置":"暂无可用放置"}</span>
    </div><div class="actions">
      ${button("priority",["低","普通","高"][p.organization.priority+1]+"优先级","",
        p.organization.priority===1?"small priority-high":"small subtle",p.id,!p.organization.available)}
      ${button("load-plan","查看配置","settings","small",p.id,!p.settings)}
      ${p.local_source && p.settings && link("matrix/from-"+p.id,"参数矩阵","plus","btn small")}
      ${button("replan","重新评估","refresh","small",p.id,!p.settings)}
      ${button("withdraw","移出","","small subtle",p.id)}
      ${p.can_launch && button("launch","核对并提交","run","small primary",p.id,!p.settings)}
    </div></div>
    <div class="queue-meta">${variantTag(p)}
      ${p.matrix && link("matrix/"+p.matrix.id,"查看矩阵 · "+p.matrix.index+" / "+p.matrix.count,"list")}
      ${p.settings && html`<span>${p.settings.group} · ${p.settings.entry}</span>
        ${p.settings.description && html`<span>${p.settings.description}</span>`}
        ${p.settings.dataset_label && html`<span>数据集标签 · ${p.settings.dataset_label}</span>`}
        <span>${p.settings.cpu} 核 · ${mib(p.settings.memory_mib)} · ${p.settings.gpu_count?p.settings.gpu_count+" × GPU · 每卡 ≥ "+mib(p.settings.min_free_mib):"CPU"} · ${runtimeLimit(p.settings.seconds)}</span>`}
      ${p.retry_of && link("detail/"+p.retry_of+"/history","重试来源 "+short(p.retry_of))}
      ${p.previous_plan && html`<span>原计划 ${short(p.previous_plan)}</span>`}
      ${p.local_source?html`<span>冻结于 ${time(p.created,true)} · 待评估</span>`:
        p.expired?html`<span>生成于 ${time(p.created,true)} · 请重新评估</span>`:
        p.review_error?html`<span>${explain(p.review_error)}</span>`:
        aged?html`<span>请刷新候选节点并重新预览</span>`:
        html`<span>${p.ready?"核对截止":"计划失效"} ${time(p.ready?p.review_until:p.expires,true)}</span>`}
      ${!p.local_source && p.choices.filter(r=>r.status!=="ELIGIBLE").map(row=>html`
        <span>${nodeName(data,row.host)} · ${[...row.blocked,...row.waiting].map(explain).join("，")}</span>`)}
    </div>
  </li>`;
}

/** @param {Dashboard} data */
function queueFilters(data) {
  const q=data.queue_page;
  const names=["active","local","ready","waiting","recheck","blocked","expired"];
  const labels=["未过期","离线草稿","待确认","等待中","需复检","阻塞","过期计划"];
  return html`<div id="queue-filters">
    <label>状态<select id="queue-scope">
      ${names.map((name,i)=>option(name,labels[i],q.scope))}
    </select></label>
    <label>项目<select id="queue-project">${option("","全部项目",q.project || "")}
      ${q.project && !data.projects.some(p=>p.name===q.project) && option(q.project,"原项目已移出",q.project)}
      ${data.projects.map(p=>option(p.name,p.name,q.project || ""))}
    </select></label>
    <label>优先级<select id="queue-priority">
      ${["","1","0","-1"].map((v,i)=>option(v,["全部","高","普通","低"][i],String(q.priority??"")))}
    </select></label>
    ${button("queue-reset","重置","","subtle small")}
  </div>`;
}

/** @param {Dashboard} data @param {boolean} expand @param {DraftPage|null} archive @param {number} page @param {boolean} [inQueue] */
function plansPanel(data,expand,archive,page,inQueue=false) {
  const held=data.runs.filter(r=>r.held);
  const plans=archive?.plans || data.plans;
  const q=data.queue_page;
  return html`<details class="panel queue" ${expand || archive || data.counts.waiting?"open":""}>
    <summary>${archive?"未提交草稿":inQueue?"匹配记录":"计划与草稿"} <span class="count">${archive?data.queue.active+data.queue.expired:q.count}</span>
      <span class="micro">已预留 ${held.length} 项 · 不自动提交</span></summary>
    <div class="spread queue-switch">
      <span class="micro">${archive?
        `已过期 ${data.queue.expired} 项 · 本页 ${plans.length} 项。重新评估不自动刷新节点。`:
        inQueue?`按优先级和创建时间排序 · 第 ${q.page+1} / ${q.last+1} 页 · 本页 ${plans.length} 项`:
        `草稿 ${data.queue.local} 项 · 就绪 ${data.queue.ready} 项 · 等待 ${data.queue.waiting} 项（其中 ${data.queue.recheck} 项需复检）· 阻塞 ${data.queue.blocked} 项。`}
        ${!archive && !inQueue && `按优先级和创建时间排序，显示前 ${plans.length} 项。`}</span>
      ${archive?link("runs/plans","返回近期计划","back"):inQueue?
        q.last>0 && html`<div class="actions">${button("queue-prev","上一页","back","small","",q.page===0)}
          ${button("queue-next","下一页","right","small","",q.page>=q.last)}</div>`:
        link("runs/drafts","全部草稿与过期计划","list")}
    </div>
    ${plans.length?html`<ul>${plans.map(item=>queueItem(data,item))}</ul>`:
      html`<p>${inQueue&&!archive?"没有符合当前条件的记录。":"没有待处理的计划。"}</p>`}
    ${archive && (archive.before || page>1) && html`<div class="actions queue-switch">
      ${button("draft-prev","上一页","back","small","",page===1)}<span>第 ${page} 页</span>
      ${button("draft-next","下一页","right","small","",!archive.before)}</div>`}
    ${held.length>0 && html`<ul class="holds">${held.map(r=>html`<li>
      ${link("detail/"+r.run,short(r.run))} · ${placement(data,r.placement)}
      · ${r.cpu} 核 · ${mib(r.memory_mib)} ${runState(r)}
    </li>`)}</ul>`}
  </details>`;
}

/** @param {Dashboard} data @param {DraftPage|null} archive @param {number} page */
export function queue(data,archive,page) {
  const active=data.runs.filter(r=>r.held);
  const c=data.queue;
  return html`<dl class="summary-strip queue-totals panel">
    <div><dt>离线草稿</dt><dd>${c.local}</dd></div>
    <div><dt>待确认</dt><dd>${c.ready}</dd></div>
    <div><dt>等待</dt><dd>${c.waiting}</dd></div>
    <div><dt>阻塞</dt><dd>${c.blocked}</dd></div>
    <div><dt>已过期</dt><dd>${c.expired}</dd></div>
    <div><dt>资源预留</dt><dd>${active.length}</dd></div>
  </dl>
  ${active.length>0 && html`<section class="section"><header class="section-heading"><h2>持有资源的尝试</h2>
    <span class="micro">即使暂不可达也保留原节点和占用</span></header>
    <div class="panel">${runTable(data,active)}</div></section>`}
  <div class="section-heading"><h2>人工调度</h2>
    ${link("matrix","参数矩阵与回查","list","btn small")}
    <span class="micro">逐项核对并批准 · 自动提交和自动重试已关闭</span></div>
  ${!archive && queueFilters(data)}
  ${plansPanel(data,true,archive,page,true)}`;
}

/** @param {Dashboard} data @param {Filters} filter @param {string[]} selected @param {boolean} expand
 * @param {DraftPage|null} archive @param {number} page */
export function experiments(data,filter,selected,expand,archive,page) {
  const groups=Array.from(new Set(data.runs.map(r=>r.group)));
  /** @param {keyof Filters} key @param {string} label @param {string[]} names */
  const choose=(key,label,names)=>html`<select name="${key}" aria-label="筛选${label}">
    ${option("","全部"+label,filter[key])}${Array.from(new Set(names)).sort().map(name=>option(name,name,filter[key]))}
  </select>`;
  return html`${plansPanel(data,expand,archive,page)}
  <div class="section-heading"><div><h2>筛选与比较</h2><span class="micro">共 ${data.runs.length} 项</span></div>
    ${button("compare","对比已选 ("+selected.length+")","compare","small","",selected.length<2)}
  </div>
  <div id="selection">${tray(data,selected)}</div>
  <section class="panel"><form id="filters" class="filterbar">
    <label class="search">${icon("search")}<input type="search" name="query" aria-label="搜索实验"
      placeholder="项目、Run、快照、标签或备注" value="${filter.query}"></label>
    <select name="project" aria-label="筛选项目">${projectOptions(data,filter.project)}</select>
    <select name="status" aria-label="筛选状态">${[
      ["","全部状态"],["running","运行中"],["starting","启动中"],["uncertain","待核对"],["completed","已完成"],
      ["failed","失败"],["cancelled","已取消"],["unsent","未发出"]
    ].map(([k,v])=>option(k,v,filter.status))}</select>
    <select name="group" aria-label="筛选实验组">${option("","全部实验组",filter.group)}
      ${groups.map(g=>option(g,g,filter.group))}</select>
    <select name="host" aria-label="筛选节点">${option("","全部节点",filter.host)}
      ${data.nodes.map(n=>option(n.key,nodeName(data,n.key),filter.host))}</select>
    ${choose("environment","环境",data.runs.map(r=>r.environment || "系统 Python"))}
    <details class="filter-more" ${(filter.after || filter.before || filter.tag || filter.archive)?"open":""}>
      <summary>日期、标签与归档</summary>
      <div class="inline">
        <label>创建自（${zone()}）<input type="date" name="after" value="${filter.after}"></label>
        <label>至<input type="date" name="before" value="${filter.before}"></label>
        ${choose("tag","标签",data.runs.flatMap(r=>r.organization.tags))}
        <select name="archive" aria-label="归档筛选">${option("","含已归档",filter.archive)}
          ${option("active","未归档",filter.archive)}${option("archived","仅归档",filter.archive)}</select>
      </div>
    </details>
    ${button("clear-filters","重置","","subtle small")}
  </form>
  <div id="filtered">${filtered(data,filter,selected)}</div></section>`;
}

/** @param {HistoryPage} log @param {string} query */
export function logText(log,query) {
  const search=query.trim().toLowerCase();
  const lines=log.text?log.text.split("\n"):[];
  if (!search) return {summary:`本页 ${lines.length} 行`,content:html`${log.text || "尚无可展示的日志行。"}`};
  const hits=[];
  for (const line of lines) {
    const i=line.toLowerCase().indexOf(search);
    if (i===-1) continue;
    const end=i+search.length;
    hits.push(html`${hits.length?"\n":""}${line.slice(0,i)}<mark>${line.slice(i,end)}</mark>${line.slice(end)}`);
  }
  return {summary:`本页匹配 ${hits.length} / ${lines.length} 行`,
    content:html`${hits.length?hits:"没有匹配的可展示行。"}`};
}

/** @param {Detail} d @param {"stdout"|"stderr"} stream @param {string} query @param {HistoryPage} log */
function logs(d,stream,query,log) {
  const current=d.files.find(f=>f.name===stream);
  const size=current?.bytes ?? current?.available;
  const older=log.end<d.logs[stream].end;
  const result=logText(log,query);
  return html`<section class="panel pad"><div class="section-heading"><div>
      <h2>增量日志</h2><span class="micro">按字节续读 · 每路每次最多 512 KiB</span></div>
      <div class="actions">
        ${d.held && button("follow","限时跟踪","pulse","",d.run,!d.can_follow,
          d.can_follow?"授权后最多续读 12 轮":"仅在刚刚核实仍在运行时可用")}
        ${button("logs","同步两路日志","down","",d.run,!d.can_recover)}
      </div></div>
    <div class="spread log-controls">
      <div class="segments">${["stdout","stderr"].map(k=>html`<button type="button" data-action="stream"
        data-value="${k}" aria-pressed="${k===stream?"true":"false"}">${k}</button>`)}</div>
      <span class="micro" id="log-count" role="status">${result.summary}</span>
      <label class="search">${icon("search")}<input type="search" id="log-query" value="${query}" maxlength="128"
         placeholder="搜索本机日志" aria-label="搜索本机日志"></label>
    </div>
    <div class="spread log-steps">
      <div class="actions">
        ${button("log-older","较早一段","back","small","",!log.before)}
        ${button("log-newer","较新一段","arrow","small","",!older)}
        ${button("log-latest","回到最新","","small subtle","",!older)}
        ${button("log-find","向前查找","search","small","",!query.trim() || !log.before,
           "在更早的本机可见记录中查找，最多 8 段")}
      </div>
      <span class="micro">${older?"历史片段":"最新片段"} · 截至第 ${log.end.toLocaleString()} 字节</span>
    </div>
    ${current?.truncated && note("日志已截断。完整性核验仅覆盖封存的部分。","warn")}
    <div class="console">
      <div class="spread"><span>${stream} · ${transferBytes(current?.offset,size)} / ${transferBytes(size,current?.offset)}</span>
        <span>${current?.verified?"完整哈希已核验":"本地片段"} · 上次同步 ${time(current?.synced_at || null,true)}</span></div>
      <pre id="log-text" tabindex="0" aria-label="训练日志">${result.content}</pre>
    </div>
    <p class="micro">仅展示可识别的训练字段与进度行。隐藏 ${log.hidden} 行。
      ${log.pending?"最后一行尚未写完。":""}每段最多 64 KiB、500 行。翻页和查找仅使用本机副本。
      行首方括号内为程序提供的时间，已换算至 UTC。完整内容可在终态核验后导出到私有目录。</p>
  </section>`;
}

/** @param {Detail} d */
function outputs(d) {
  return html`<section class="panel">
    <div class="panel-heading"><h2>结果与检查点</h2>
      <div class="actions">
        ${button("task-run","在同步中心查看","list","",d.run)}
        ${button("sync-selected","同步已选文件","down","",d.run,!d.can_recover)}
        ${button("collect","补齐已选文件","box","",d.run,!d.files.some(f=>f.can_collect),
          "仅取回已封存的日志和小产物，最多 16 轮")}
      </div></div>
    <div id="object-checking" class="object-checking" role="status"></div>
    <div class="table-wrap"><table class="task-table output-table">
      <thead><tr><th>选择</th><th>名称</th><th>远端大小</th><th>本地进度</th>
        <th>完整性</th><th>文件身份</th><th>操作</th></tr></thead>
      <tbody>${d.files.map(f=>html`<tr>
        <td data-name="选择"><input type="checkbox" name="outputs" value="${f.name}" aria-label="选择 ${f.name}"
          ${!f.can_read || !d.can_recover || f.saved_copy ? "disabled":""}></td>
        <td data-name="名称"><strong class="mono">${f.name}</strong><span class="sub">${{log:"日志",artifact:"文本结果",checkpoint:"远端检查点"}[f.kind]}</span></td>
        <td data-name="远端大小">${transferBytes(f.bytes ?? f.available,f.offset)}${f.truncated && html`<span class="sub">已截断</span>`}</td>
        <td data-name="本地进度">${f.kind==="checkpoint" && !f.offset?"未取回":transferBytes(f.offset,f.bytes ?? f.available)}
          ${f.download && html`<span class="sub">${f.download.ranges} 段已核验</span>`}
          ${f.download?.error && html`<span class="sub danger-text">${explain(f.download.error)}</span>`}
          ${analysisProgress(f)}</td>
        <td data-name="完整性">${f.error?html`<span class="danger-text">${explain(f.error)}</span>`:
          f.verified?status("VERIFIED","完整核验"): f.can_finalize?"待本机发布":
          f.download?.offset?"部分取回":f.kind==="checkpoint" && f.identity?"仅元数据":
          f.identity?"远端已封存":f.synced_at?"已校验片段":"尚待核实"}
          ${needsText(f) && html`<span class="sub">分析需另批补齐文本</span>`}
          ${f.download?.checksum?html`<span class="sub">本机 SHA-256 ${hash(f.download.checksum,10)}</span>`:
          f.sha256 && html`<span class="sub">SHA-256 ${hash(f.sha256,10)}</span>`}</td>
        <td data-name="文件身份">${hash(f.identity,10)}</td>
        <td data-name="操作"><div class="task-actions">${f.saved_copy ? button("export","导出","down","small",f.name):
          f.kind==="checkpoint" ? button("location","定位","source","small",f.name,!f.can_locate):
          button("sync-one",needsText(f)?"同步文本":"同步","down","small",f.name,!f.can_read || !d.can_recover,
            needsText(f)?"从原节点另读一段，或勾选后补齐文本":"同步下一段")}
          ${objectButtons(f)}</div></td>
      </tr>`)}</tbody>
    </table></div>
    <p class="panel-foot">每轮可读 1–3 项，每项最多 512 KiB。「补齐」会续读最多 16 轮，直到所选内容完整核验。
      分段取回每次只选一个封存文件，暂停后保留已核验进度。分析进度单独核验。检查点原回执只记录大小和文件身份。</p>
  </section>`;
}

/** @type {Record<string,string>} */
const eventNames={
  accepted:"Runner 接受",supervisor:"监督进程已登记",spawn:"已创建直接子进程",ready:"解释器和设备核验成功",
  started:"已放行入口",deadline:"到达时限",cancel_requested:"已收到取消请求",
  signal_sent:"已向核验的直接子进程发送信号", signal_unverified:"无法核验发信号的条件",
  exited:"观察到进程退出",rejected:"请求被拒绝"
};

/** @param {Detail} d */
function timeline(d) {
  return html`<section class="panel pad"><h3>事件链</h3>
    <ol class="timeline">
      <li><strong>本机确认与预留</strong>${time(d.created_at,true)}${hash(d.approval)}</li>
      ${d.release_at && html`<li><strong>通过发送围栏</strong>${time(d.release_at,true)}
        ${hash(d.submission)}</li>`}
      ${d.events.map(e=>html`<li><strong>${eventNames[e.kind] || e.kind}</strong>
        ${time(e.at,true)}${hash(e.digest)}</li>`)}
    </ol>
    <p class="micro">${localRefusal(d)?"仅有控制端记录，没有 Runner 事件回执。":
      "批准和发送来自控制端。其余事件按原 Attempt 回放，时间来自 Runner，精确到秒。"}</p>
    ${d.clock_reversed && note("节点事件的时钟有倒退。保留原始时刻和事件顺序，无法确认耗时。","warn")}
  </section>`;
}

/** @param {Detail} d */
function admission(d) {
  if (d.checks.length===0) return null;
  return html`<section class="panel pad launch-checks" aria-label="启动资源复核">
    <h3>启动资源复核</h3>
    ${d.checks.map(c=>html`<div class="launch-check">
      <strong>${c.stage==="preflight"?"提交前预检":"创建进程前复检"}</strong>
      <span>CPU ${c.cpu} 核 · 可用内存 ${mib(c.memory_mib)}</span>
      ${(c.devices || (c.gpu?[c.gpu]:[])).map((card,i)=>html`<span>${c.devices?"cuda:"+i+" · ":""}${gpuName(card)} · 利用率 ${card.utilization}%</span>
        <span>显存空闲 ${mib(card.free_mib)} / ${mib(card.total_mib)} · 已用 ${mib(card.used_mib)}</span>`)}
    </div>`)}
    <p class="micro">预检无独立时间戳。各项为检查时的容量，不能据此推算本次进程消耗。${d.checks.some(c=>c.gpu || c.devices)?"空闲和已用显存分开采样。":""}</p>
  </section>`;
}

/** @param {Detail} d */
function inputReview(d) {
  const check=d.input_review;
  if (!check) return "";
  const verdict={SAME:"一致",CHANGED:"已变化",MISSING:"未登记",UNKNOWN:"待核对"};
  return html`<section class="panel pad input-review"><h3>原输入核对</h3>
    <p class="micro">登记 ${time(check.registered_at,true)} · 新调查 ${check.surveyed_at?time(check.surveyed_at,true):"暂无有效记录"}</p>
    <div class="table-wrap"><table><thead><tr><th>原输入</th><th>本机登记</th><th>指纹或目录</th></tr></thead>
    <tbody>${check.items.map(item=>html`<tr>
      <td data-name="原输入">${item.kind==="environment"?"环境":item.kind==="model"?"模型":"数据集"} · ${item.name}</td>
      <td data-name="本机登记">${verdict[item.declared]}</td>
      <td data-name="指纹或目录">${verdict[item.observed]}</td></tr>`)}
    </tbody></table></div>
    <p class="micro">按原部署对照登记与后续有效调查。目录身份一致仍需另核对数据内容和版本。</p>
  </section>`;
}

/** @param {Detail} d */
function proof(d) {
  const s=d.settings;
  return html`<section class="panel pad"><div class="spread"><h3>来源与执行依据</h3>
    ${button("verify","核验本机记录","shield","small",d.run)}</div>
    <dl class="facts">
      ${pairRow("Run",hash(d.run))}${pairRow("Attempt",hash(d.attempt))}
      ${pairRow("源码快照",hash(d.snapshot))}${pairRow("本地来源",hash(d.origin))}
      ${d.git && pairRow("Git HEAD",hash(d.git))}
      ${pairRow("输入摘要",hash(d.input))}
      ${ancestry(d.baseline,d.variant)}
      ${pairRow("环境指纹",hash(d.environment_sha256))}${pairRow("部署摘要",hash(d.runner))}
      ${d.references.map(r=>pairRow(r.name,hash(r.identity)))}
      ${pairRow("已预检",d.preflight?"是":"无记录")}
      ${!localRefusal(d) && pairRow("退出码",d.code ?? "未核实")}
      ${d.signal && pairRow("信号",eventNames[d.signal] || d.signal)}
    </dl></section>
    ${s && html`<section class="panel pad"><h3>已确认的项目配置</h3>
      <dl class="facts">${pairRow("入口",s.entry)}${pairRow("实验组",s.group)}
      ${pairRow("启动检查",s.imports.join(", ") || "无")}
      ${pairRow("源码",bytes(d.source_bytes)+" · "+s.files.length+" 个文件")}</dl>
      <p class="micro">结构化参数</p><pre class="code-block">${JSON.stringify(s.argv,null,2)}</pre>
      ${button("run-files","核对快照文件","list","small",d.run)}
    </section>`}`;
}

/** @type {Record<string,string>} */
const failureHints={
  IMPORT_MISSING:"程序未能找到模块。请检查快照中是否缺少本地模块，并在原环境中核对已登记的依赖。",
  IMPORT_INCOMPATIBLE:"程序导入模块时出错。请核对实际解释器、库搜索路径和依赖版本。",
  PATH_MISSING:"程序报告找不到文件或目录。请核对快照文件、数据引用和模型引用。",
  ACCESS_DENIED:"程序报告权限不足。请核对原账户的读取权限与实验输出目录，不要修改共享权限。",
  MEMORY:"程序无法分配内存。请核对工作集、输入大小和主机可用内存。",
  CUDA_MEMORY:"程序报告 CUDA 显存不足。请核对模型大小、批次和设备显存需求。",
  CUDA_RUNTIME:"程序报告 CUDA 运行时错误。请核对启动证据、驱动与框架版本。",
  CUDA_NOT_REQUESTED:"此实验仅申请 CPU，程序却报告 CUDA 异常。请核对训练代码和设备参数，实际分配以启动证据为准。",
  STORAGE:"程序报告写入空间不足。请核对存储配额与实验输出，不要清理共享目录。",
  SHAPE:"程序报告张量形状不匹配。请核对输入维度、批次和模型配置。",
  TYPE:"程序报告类型错误。请核对入口参数、输入类型与依赖接口。",
  INDEX:"程序报告键或索引错误。请核对数据字段、索引范围和标签映射。",
  ASSERTION:"程序触发断言。请在本机查看原始标准错误并核对输入条件。",
  ARITHMETIC:"程序报告数值运算错误。请核对输入数值和训练稳定性。",
  SYNTAX:"程序报告语法或缩进错误。请核对冻结源码与解释器版本。",
  VALUE_MISMATCH:"程序报告数值或输入不一致。请核对数据格式、输入形状和配置约束。",
  VALUE:"程序报告参数值错误。请核对输入数据、入口参数和配置。",
  EMPTY:"标准错误为空，无法从此文件获取线索。",
  UNAVAILABLE:"远端未提供可用的标准错误。请检查结果文件与启动证据。",
  NOT_RETRIEVED:"本机尚未取回标准错误。核对原实验后，可按需同步。",
  PARTIAL:"标准错误尚未完整取回。请检查游标并继续同步。",
  TRUNCATED:"标准错误在远端已截断。请查看保存下来的片段与事件记录。",
  UNCLASSIFIED:"没有识别出明确的异常类别。可在本机导出标准错误进一步核对。"
};

/** @param {Detail} d */
function diagnosis(d) {
  const info=d.diagnosis;
  if (!info) return null;
  const stderr=d.files.find(f=>f.name==="stderr");
  const label=d.code==null?"退出状态待核对":d.code<0?"退出信号 "+(-d.code):"退出码 "+d.code;
  const request=d.reason==="deadline"?"已到时限":d.reason==="cancel_requested"?"曾请求取消":"";
  const signal=d.signal==="signal_sent"?"已发出信号":d.signal==="signal_unverified"?"信号对象未获核验":"";
  const hint=failureHints[info.hint || info.state] || failureHints.UNCLASSIFIED;
  return html`<section class="panel pad fault" aria-label="失败排查">
    <header class="section-heading"><h3>${icon("warning",17)} 失败排查</h3>
      <strong>${[label,request,signal].filter(Boolean).join(" · ")}</strong></header>
    <p>${hint}</p>
    <div class="spread"><span class="micro">
      ${info.hint?"线索来自已核验的标准错误，仅供排查。":"标准错误"}
      ${info.sha256 && hash(info.sha256)}</span>
      <div class="actions">
        ${link("detail/"+d.run+"/history","启动与退出证据","list","text-link")}
        ${stderr?.verified?button("export","本机导出 stderr","down","small","stderr"):
          stderr?.can_read && button("sync-one","同步 stderr","down","small","stderr")}
      </div>
    </div>
  </section>`;
}

/** @param {Dashboard} data @param {Detail} d */
function overview(data,d) {
  const gpu=d.runtime?.checked;
  return html`${d.held && trainingPanel(d,true)}<div class="detail-grid">
    <section class="panel pad"><h3>执行记录</h3>
      <dl class="facts">
        ${pairRow("原始放置",placement(data,d.placement))}
        ${pairRow("资源请求",d.cpu+" 核 · "+mib(d.memory_mib)+" · "+runtimeLimit(d.seconds))}
        ${pairRow("协作预留",html`${d.held?"保留中":"已释放"} · ${link("recovery/"+d.run,"核对预留")}`)}
        ${pairRow("已接收",d.accepted_at?time(d.accepted_at,true):"尚无接收回执")}
        ${pairRow("运行时核验",time(d.ready_at,true))}
        ${pairRow("入口放行",time(d.started_at,true))}
        ${pairRow("终态",time(d.finished_at,true))}
        ${d.spawned_at && pairRow("创建进程至退出",elapsed(d.process_seconds,d.clock_reversed))}
        ${d.started_at && pairRow("入口放行至退出",elapsed(d.entry_seconds,d.clock_reversed))}
        ${d.code!==null && pairRow(d.code<0?"退出信号":"退出码",String(Math.abs(d.code)))}
        ${pairRow("执行环境",d.environment || "系统 Python")}
        ${d.runtime && pairRow("运行时",["Python "+d.runtime.python,d.runtime.torch && "Torch "+d.runtime.torch,
          d.runtime.cuda && "CUDA "+d.runtime.cuda].filter(Boolean).join(" · "))}
        ${d.packages.length>0 && pairRow("导入版本",d.packages.map(p=>p.name+" "+(p.version || "未知")).join(" · "))}
        ${d.runtime?.devices?.map((card,i)=>pairRow("cuda:"+i+" 核验","UUID 尾号 "+card.suffix+" · CUDA ["+card.result.join(", ")+"] · "+mib(card.total_mib)))}
        ${gpu && !d.runtime?.devices && pairRow("设备核验","UUID 尾号 "+gpu.suffix+" · CUDA ["+d.runtime?.result?.join(", ")+"]")}
        ${gpu && !d.runtime?.devices && pairRow("进程可见显存",mib(d.runtime?.device_mib))}
        ${gpu && pairRow("CUDA 驱动 API 值",d.runtime?.driver_api)}
      </dl>
    </section>
    ${overviewMetrics(d)}
  </div>
  ${progress(d)}
  <section class="section">${charts([d])}${samples(d)}</section>
  ${matrix(d)}`;
}

/** @param {Detail} d */
function alternatives(d) {
  if (!d.routes) return note("备用路线记录无法核验。请保留原部署，在本机检查登记与审计。","warn");
  if (!d.routes.length) return html`<details class="panel pad route-method">
    <summary>通过其他已批准的 SSH 路线核对</summary>
    <p>此部署未登记备用路线。如果站点提供了独立入口，先在可信终端用
      <code>research register-route</code> 核对同一账号、端点与独立主机密钥。原节点和预留保持不变。</p>
  </details>`;
  const network={native:"原生 SSH","institution-vpn":"机构 VPN","external-overlay":"外部覆盖网"};
  const labels={VERIFIED:"上次回执已核实",TIMEOUT:"上次超时",BLOCKED:"核对未通过，已停用",
    INCOMPLETE:"上次未完成，已停用",RETIRED:"已撤回",UNTESTED:"尚未核对"};
  return html`<section class="panel pad route-method" aria-label="备用路线">
    <header class="section-heading"><h3>备用路线</h3><span class="micro">同一部署 · 当前可达性未知</span></header>
    <p class="micro">按登记优先级排列。仅核对原实验，不自动换路。网络类型由操作者声明，实际独立性须在站点核实。</p>
    ${d.routes.map(r=>html`<div class="route-row">
      <div><strong>${network[r.network]} · ${hash(r.key,10)}</strong><span class="sub">
        顺序 ${r.priority} · ${labels[r.state]}</span></div>
      <div><span>${r.at?time(r.at,true):"无核对记录"}</span>
        ${r.at && html`<span class="sub">${r.same_attempt?"本次实验":"同部署其他实验"}</span>`}</div>
      <div>${["VERIFIED","UNTESTED","TIMEOUT"].includes(r.state) &&
        button("route-status","审核并核对","shield","small",r.key,!d.can_recover,"单独审核这条路线，最多两次 SSH 连接")}</div>
    </div>`)}
  </section>`;
}

/** @param {Dashboard} data @param {Detail} d */
function historyPanel(data,d) {
  return html`<div class="detail-grid"><div class="stack">${timeline(d)}${admission(d)}
    <section class="panel pad"><h3>提交时的候选节点</h3>${choices(data,d.choices)}</section></div>
    <div class="stack">${inputReview(d)}${proof(d)}</div></div>`;
}

/** @param {Dashboard} data @param {Detail} d @param {PaneName} pane
 * @param {"stdout"|"stderr"} stream @param {string} query @param {HistoryPage} log */
export function experiment(data,d,pane,stream,query,log) {
  const local=localRefusal(d);
  const current=data.project_groups.some(g=>g.current && g.project_scope===d.project_scope);
  const blocked=current?"":"实验登记与当前项目无法匹配，不能复用配置或准备重试。";
  const header=html`<section class="run-header panel pad">
    <div class="spread">
      <div class="run-heading"><h2>${d.project}</h2>${runState(d)}
        <span class="micro">${d.group}</span>${registrationTag(data,d.project_scope)}</div>
      <div class="actions">
        ${button("organize","整理实验","settings","small",d.run,!d.organization.available)}
        ${!local && d.can_retry && button("retry-draft","准备重试","refresh","small",d.run,!current,blocked)}
        ${button("duplicate","复用配置","copy","small",d.run,!d.settings || d.needs_check || !current,blocked)}
        ${button("save-template","保存模板","source","small",d.run,!d.settings)}
        ${!local && html`${button("report","生成报告","source","small",d.run,!d.finished_at,
          d.finished_at?"从本机核验结果生成私有报告":"需要已核实的终态回执")}
        ${button("status","核对状态","refresh","small",d.run,!d.can_recover)}
        ${d.routes?.length && pane!=="history"?link("detail/"+d.run+"/history","备用路线","shield","btn small"):html``}
        ${button("logs","同步日志","down","small primary",d.run,!d.can_recover)}
        ${button("cancel","请求取消","stop","small danger",d.run,!d.can_cancel,
          d.can_cancel?"核对身份并请求终止":"仅支持已验证且状态新鲜的运行中实验")}`}
      </div>
    </div>
    ${!current && note(blocked,"warn")}
    ${experimentLabel(d)}
    <div class="run-meta">
      <span>Run ${hash(d.run)}</span><span>Attempt ${hash(d.attempt)}</span>
      ${local?html`<span>本机已核销 · ${d.error}</span>`:html`
        <span>上次核对 ${time(d.observed_at,true)}</span>
        <span>${d.execution} · ${d.observation}</span>
        <span>尝试 1 / 1 · 自动重试 ${d.automatic_retries} 次</span>`}
      ${d.retry_of && link("detail/"+d.retry_of+"/history","重试来源 "+short(d.retry_of))}
    </div>
    ${d.accepted_at && !d.started_at && d.held && note("已收到接收回执，尚无入口放行记录。原尝试仍须核对。","warn")}
    ${!d.organization.available && note("整理信息不可用。请在本机自检原记录。","warn")}
    ${(d.organization.tags.length || d.organization.note || d.organization.archived) && html`<div class="run-labels">
      ${d.organization.archived && status("ARCHIVED")}
      ${d.organization.tags.map(tag=>html`<span class="tag-text">#${tag}</span>`)}
      ${d.organization.note && html`<span>${d.organization.note}</span>`}
    </div>`}
  </section>
  <div id="transfer" hidden></div>`;
  if (local) return html`${header}
    ${note(explain(d.error)+" 实验未启动，计算预留已释放。存储预算仍计入源码和元数据。再次运行需新建计划并另行批准。")}
    ${historyPanel(data,d)}`;
  return html`${header}
  ${pane==="overview" && diagnosis(d)}
  ${d.error && note(explain(d.error)+" · "+d.error,"bad")}
  ${d.recovery_error && html`<div class="attention-bar">${icon("shield")}
    <div><strong>远端操作暂停</strong><br>${explain(d.recovery_error)}
      仍可查看本机记录和导出已核验文件。</div>
    <a class="text-link" href="#nodes/${d.placement.host}">核对原节点 ${icon("right",15)}</a></div>`}
  ${d.phase==="PREPARING" && note("尚未越过发送步骤。请先等待原控制端完成。若已确认其退出，可在终端核对后使用 research release-unsent 释放本地预留。","warn")}
  ${d.needs_check && d.phase!=="PREPARING" && d.control!=="CANCEL_REQUESTED" && !d.recovery_error &&
    note("当前执行情况尚未核实。保留原节点与资源预留，请先核对状态，不要另行提交。","warn")}
  ${d.held && d.control==="CANCEL_REQUESTED" && note("已记录取消请求，仍需核对进程退出证据。","warn")}
  <nav class="tabs" aria-label="实验内容">
    ${[["overview","概况与指标"],["training","训练追踪"],["logs","训练日志"],["outputs","结果文件"],["history","配置与证据"]].map(([key,label])=>html`
      <a href="#detail/${d.run}/${key}" aria-current="${pane===key?"page":"false"}">${label}</a>`)}
  </nav>
  ${pane==="training"?trainingPanel(d,false):pane==="logs"?logs(d,stream,query,log):pane==="outputs"?outputs(d):pane==="history"?
    html`${alternatives(d)}${historyPanel(data,d)}`:overview(data,d)}`;
}
