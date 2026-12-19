import {
  button, bytes, empty, explain, hash, html, icon, link, metricLabel, mib, nodeName,
  note, option, pairRow, percent, placement, runState, runTable, short, status, time
} from "./common.js";
import {charts,latest} from "./charts.js";
import {choices} from "./compose.js";
import {ancestry,variantTag} from "./templates.js";

/** @param {string} value */
export function filters(value="") {
  return {query:"",status:value==="plans"?"":value,group:"",host:""};
}

/** @param {RunRow} r @param {string} key */
function matches(r,key) {
  const uncertain=r.held && (r.observation!=="FRESH" || r.execution==="UNKNOWN");
  switch(key) {
    case "running":return r.held && !uncertain;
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
    && [r.run,r.attempt,r.project,r.group,r.environment || "",r.snapshot].join(" ").toLowerCase().includes(query));
  return runTable(data,rows,true,selected);
}

/** @param {Dashboard} data @param {Plan} p */
function queueItem(data,p) {
  const aged=p.ready && !p.can_launch;
  return html`<li class="queue-item">
    <div class="spread"><div class="inline">
      ${status(aged?"STALE":p.ready?"READY":p.choices[0].status)}
      <strong>${p.settings?.project || "受保护项目"}</strong><code>${short(p.id)}</code>
      <span>${p.placement?placement(data,p.placement):"暂无可用放置"}</span>
    </div><div class="actions">${button("load-plan","查看配置","settings","small",p.id,!p.settings)}
      ${p.can_launch && button("launch","核对并提交","run","small primary",p.id,!p.settings)}
    </div></div>
    <div class="queue-meta">${variantTag(p)}
      ${aged?html`<span>请刷新候选节点并重新预览</span>`:
        html`<span>${p.ready?"核对截止":"计划失效"} ${time(p.ready?p.review_until:p.expires,true)}</span>`}
      ${p.choices.filter(r=>r.status!=="ELIGIBLE").map(row=>html`
        <span>${nodeName(data,row.host)} · ${[...row.blocked,...row.waiting].map(explain).join("，")}</span>`)}
    </div>
  </li>`;
}

/** @param {Dashboard} data @param {Filters} filter @param {string[]} selected @param {boolean} expand */
export function experiments(data,filter,selected,expand) {
  const groups=Array.from(new Set(data.runs.map(r=>r.group)));
  const held=data.runs.filter(r=>r.held);
  return html`<details class="panel queue" ${expand || data.counts.waiting?"open":""}>
    <summary>放置计划 <span class="count">${data.plans.length}</span>
      <span class="micro">已预留 ${held.length} 项 · 不自动提交</span></summary>
    <p class="micro">显示最近 25 份预览中未失效的计划。这里只记录预览时的条件，确认时重新校验。</p>
    ${data.plans.length?html`<ul>${data.plans.map(item=>queueItem(data,item))}</ul>`:
      html`<p>没有待处理的计划。</p>`}
    ${held.length>0 && html`<ul class="holds">${held.map(r=>html`<li>
      ${link("detail/"+r.run,short(r.run))} · ${placement(data,r.placement)}
      · ${r.cpu} 核 · ${mib(r.memory_mib)} ${runState(r)}
    </li>`)}</ul>`}
  </details>
  <div class="section-heading"><div><h2>实验记录</h2><span class="micro">共 ${data.runs.length} 项</span></div>
    ${button("compare","对比已选 ("+selected.length+")","compare","small","",selected.length<2)}
  </div>
  <section class="panel"><form id="filters" class="filterbar">
    <label class="search">${icon("search")}<input type="search" name="query" aria-label="搜索实验"
      placeholder="搜索项目、Run、Attempt 或快照" value="${filter.query}"></label>
    <select name="status" aria-label="筛选状态">${[
      ["","全部状态"],["running","运行中"],["uncertain","待核对"],["completed","已完成"],
      ["failed","失败"],["cancelled","已取消"],["unsent","未发出"]
    ].map(([k,v])=>option(k,v,filter.status))}</select>
    <select name="group" aria-label="筛选实验组">${option("","全部实验组",filter.group)}
      ${groups.map(g=>option(g,g,filter.group))}</select>
    <select name="host" aria-label="筛选节点">${option("","全部节点",filter.host)}
      ${data.nodes.map(n=>option(n.key,nodeName(data,n.key),filter.host))}</select>
    ${button("clear-filters","重置","","subtle small")}
  </form>
  <div id="filtered">${filtered(data,filter,selected)}</div></section>`;
}

/** @param {LogView} log @param {string} query */
export function logText(log,query) {
  const search=query.trim().toLowerCase();
  const lines=log.text.split("\n");
  return search ? lines.filter(line=>line.toLowerCase().includes(search)).join("\n") || "没有匹配的可展示行。" :
    log.text || "尚无可展示的日志行。";
}

/** @param {Detail} d @param {"stdout"|"stderr"} stream @param {string} query @param {LogView} log */
function logs(d,stream,query,log) {
  const current=d.files.find(f=>f.name===stream);
  const older=log.end<d.logs[stream].end;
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
      <label class="search">${icon("search")}<input type="search" id="log-query" value="${query}"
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
    <div class="console">
      <div class="spread"><span>${stream} · ${bytes(current?.offset)} / ${bytes(current?.bytes ?? current?.available)}</span>
        <span>${current?.verified?"完整哈希已核验":"本地片段"} · ${time(current?.synced_at || null,true)}</span></div>
      <pre id="log-text" tabindex="0" aria-label="训练日志">${logText(log,query)}</pre>
    </div>
    <p class="micro">仅展示可识别的训练字段与进度行。隐藏 ${log.hidden} 行。
      ${log.pending?"最后一行尚未写完。":""}每段最多 64 KiB、500 行。翻页和查找仅使用本机副本。
      完整内容可在终态核验后导出到私有目录。</p>
  </section>`;
}

/** @param {Detail} d */
function outputs(d) {
  return html`<section class="panel">
    <div class="panel-heading"><h2>结果与检查点</h2>
      <div class="actions">
        ${button("sync-selected","同步已选文件","down","",d.run,!d.can_recover)}
        ${button("collect","补齐已选文件","box","",d.run,!d.files.some(f=>f.can_collect),
          "仅取回已封存的日志和小产物，最多 16 轮")}
      </div></div>
    <div class="table-wrap"><table>
      <thead><tr><th>选择</th><th>名称</th><th>远端大小</th><th>本地进度</th>
        <th>完整性</th><th>文件身份</th><th>操作</th></tr></thead>
      <tbody>${d.files.map(f=>html`<tr>
        <td><input type="checkbox" name="outputs" value="${f.name}" aria-label="选择 ${f.name}"
          ${!f.can_read || !d.can_recover || f.verified ? "disabled":""}></td>
        <td><strong class="mono">${f.name}</strong><span class="sub">${{log:"日志",artifact:"文本结果",checkpoint:"远端检查点"}[f.kind]}</span></td>
        <td>${bytes(f.bytes ?? f.available)}${f.truncated && html`<span class="sub">已截断</span>`}</td>
        <td>${f.kind==="checkpoint"?"未取回":bytes(f.offset)}</td>
        <td>${f.error?html`<span class="danger-text">${f.error}</span>`:
          f.verified?status("VERIFIED","完整核验"): f.kind==="checkpoint" && f.identity?"仅元数据":
          f.identity?"远端已封存":f.synced_at?"已校验片段":"尚待核实"}
          ${f.sha256 && html`<span class="sub">SHA-256 ${hash(f.sha256,10)}</span>`}</td>
        <td>${hash(f.identity,10)}</td>
        <td>${f.verified ? button("export","导出","down","small",f.name):
          f.kind==="checkpoint" ? button("location","定位","source","small",d.run,!f.identity):
          button("sync-one","同步","down","small",f.name,!f.can_read || !d.can_recover)}</td>
      </tr>`)}</tbody>
    </table></div>
    <p class="panel-foot">每轮可读 1–3 项，每项最多 512 KiB。「补齐」会续读最多 16 轮，直到所选内容完整核验。
      检查点只索引大小与文件身份，未取回或计算完整内容哈希。</p>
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
    <p class="micro">时间来自对应控制端或 Runner。事件摘要按原 Attempt 顺序回放校验。</p>
  </section>`;
}

/** @param {Detail} d */
function proof(d) {
  const s=d.settings;
  return html`<section class="panel pad"><h3>来源与执行依据</h3>
    <dl class="facts">
      ${pairRow("Run",hash(d.run))}${pairRow("Attempt",hash(d.attempt))}
      ${pairRow("源码快照",hash(d.snapshot))}${pairRow("本地来源",hash(d.origin))}
      ${d.git && pairRow("Git HEAD",hash(d.git))}
      ${pairRow("输入摘要",hash(d.input))}
      ${ancestry(d.baseline,d.variant)}
      ${pairRow("环境指纹",hash(d.environment_sha256))}${pairRow("部署摘要",hash(d.runner))}
      ${d.references.map(r=>pairRow(r.name,hash(r.identity)))}
      ${pairRow("已预检",d.preflight?"是":"无记录")}
      ${pairRow("退出码",d.code ?? "未核实")}
      ${d.signal && pairRow("信号",eventNames[d.signal] || d.signal)}
    </dl></section>
    ${s && html`<section class="panel pad"><h3>已确认的项目配置</h3>
      <dl class="facts">${pairRow("入口",s.entry)}${pairRow("实验组",s.group)}
      ${pairRow("启动检查",s.imports.join(", ") || "无")}
      ${pairRow("源码",bytes(d.source_bytes)+" · "+s.files.length+" 个文件")}</dl>
      <p class="micro">结构化参数</p><pre class="code-block">${JSON.stringify(s.argv,null,2)}</pre>
      <details><summary>冻结文件</summary><ul class="files">${s.files.map(f=>html`<li><code>${f}</code></li>`)}</ul></details>
    </section>`}`;
}

/** @param {Dashboard} data @param {Detail} d */
function overview(data,d) {
  const metrics=latest(d);
  const gpu=d.runtime?.checked;
  const evidence=d.metrics?"已核验 · "+d.metrics.source:"日志最近采样";
  const hasMetrics=Object.keys(metrics).length>0;
  const train=d.logs.stdout.samples.filter(x=>typeof x.step==="number");
  const last=train.at(-1);
  const split=metrics.split==="test"?"测试集":metrics.split==="valid"?"验证集":"";
  const rows = Object.entries(metrics).filter(([k,v])=>typeof v==="number" &&
    !["step","accuracy","loss","uar"].includes(k));
  return html`<div class="detail-grid">
    <section class="panel pad"><h3>执行记录</h3>
      <dl class="facts">
        ${pairRow("原始放置",placement(data,d.placement))}
        ${pairRow("资源请求",d.cpu+" 核 · "+mib(d.memory_mib)+" · "+d.seconds+" 秒")}
        ${pairRow("协作预留",d.held?"保留中":"已释放")}
        ${pairRow("收到启动证据",time(d.started_at,true))}
        ${pairRow("终态",time(d.finished_at,true))}
        ${pairRow("执行环境",d.environment || "系统 Python")}
        ${d.runtime && pairRow("运行时",["Python "+d.runtime.python,d.runtime.torch && "Torch "+d.runtime.torch,
          d.runtime.cuda && "CUDA "+d.runtime.cuda].filter(Boolean).join(" · "))}
        ${gpu && pairRow("设备核验","UUID 尾号 "+gpu.suffix+" · CUDA ["+d.runtime?.result?.join(", ")+"]")}
      </dl>
    </section>
    <section class="panel pad">
      <div class="spread"><h3>${split}指标</h3><span class="micro">${hasMetrics?evidence:"尚无采样"}</span></div>
      ${hasMetrics ? html`<div class="metric-grid">
         ${[["Step",metricLabel(metrics.step ?? last?.step ?? metrics.completed)],
           ["Loss",metricLabel(metrics.loss ?? last?.loss)],["Accuracy",percent(metrics.accuracy ?? last?.accuracy)],
           ["UAR",percent(metrics.uar)]].map(([label,value])=>html`<div><span>${label}</span><b>${value}</b></div>`)}
        </div>
        ${last && typeof last.epochs==="number" && typeof last.step==="number" && html`
          <label class="micro">已记录 ${last.step} / ${last.epochs} 轮
            <progress class="capacity" max="${last.epochs}" value="${last.step}"></progress></label>`}
        ${rows.length>0 && html`<details><summary>更多数值</summary>
          <dl class="facts">${rows.map(([k,v])=>pairRow(k,metricLabel(v)))}</dl></details>`}
        ${d.metrics?.limited && note("曲线使用最近 1,024 条采样。")}
      `:empty("尚未取得指标","同步日志或已封存的 JSON 结果。","chart")}
      <div class="actions end">${link("detail/"+d.run+"/outputs","查看结果","box")}
        ${link("detail/"+d.run+"/logs","查看日志","log")}</div>
    </section>
  </div>
  <section class="section">${charts([d])}</section>`;
}

/** @param {Dashboard} data @param {Detail} d @param {PaneName} pane
 * @param {"stdout"|"stderr"} stream @param {string} query @param {LogView} log */
export function experiment(data,d,pane,stream,query,log) {
  return html`<section class="run-header panel pad">
    <div class="spread">
      <div class="run-heading"><h2>${d.project}</h2>${runState(d)}
        <span class="micro">${d.group}</span></div>
      <div class="actions">
        ${button("duplicate","复用配置","copy","small",d.run,!d.settings)}
        ${button("save-template","保存模板","source","small",d.run,!d.settings)}
        ${button("status","核对状态","refresh","small",d.run,!d.can_recover)}
        ${button("logs","同步日志","down","small primary",d.run,!d.can_recover)}
        ${button("cancel","请求取消","stop","small danger",d.run,!d.can_cancel,
          d.can_cancel?"核对身份并请求终止":"仅支持已验证且状态新鲜的运行中实验")}
      </div>
    </div>
    <div class="run-meta">
      <span>Run ${hash(d.run)}</span><span>Attempt ${hash(d.attempt)}</span>
      <span>上次核对 ${time(d.observed_at,true)}</span>
      <span>${d.execution} · ${d.observation}</span>
    </div>
  </section>
  <div id="transfer" hidden></div>
  ${d.error && note(explain(d.error)+" · "+d.error,"bad")}
  ${d.held && (d.observation!=="FRESH" || d.execution==="UNKNOWN") &&
    note("当前执行情况尚未核实。保留原节点与资源预留，请先核对状态，不要另行提交。","warn")}
  ${d.held && d.control==="CANCEL_REQUESTED" && note("已记录取消请求，仍需核对进程退出证据。","warn")}
  <nav class="tabs" aria-label="实验内容">
    ${[["overview","概况与指标"],["logs","训练日志"],["outputs","结果文件"],["history","配置与证据"]].map(([key,label])=>html`
      <a href="#detail/${d.run}/${key}" aria-current="${pane===key?"page":"false"}">${label}</a>`)}
  </nav>
  ${pane==="logs"?logs(d,stream,query,log):pane==="outputs"?outputs(d):pane==="history"?
    html`<div class="detail-grid"><div class="stack">${timeline(d)}
      <section class="panel pad"><h3>提交时的候选节点</h3>${choices(data,d.choices)}</section></div>
      <div class="stack">${proof(d)}</div></div>`:overview(data,d)}`;
}

/** @param {Dashboard} data @param {Detail[]} details */
export function comparison(data,details) {
  if (details.length<2) return html`<div class="panel">${empty("选择 2–4 个实验",
      "从实验记录中勾选实验，即可并排查看同一指标、运行参数与来源。","compare")}
      ${link("runs","选择实验","list","btn center")}</div>`;
  /** @type {[string,(d:Detail)=>unknown][]} */
  const rows=[
    ["实验组",d=>d.group],["状态",run=>runState(run)],["放置",d=>placement(data,d.placement)],
    ["入口",d=>d.settings?.entry || "—"],["argv",d=>html`<code>${JSON.stringify(d.settings?.argv || [])}</code>`],
    ["快照",d=>hash(d.snapshot)],["环境",d=>d.environment || "系统 Python"],
    ["环境指纹",d=>hash(d.environment_sha256)],["CUDA",d=>d.runtime?.cuda || "—"],
    ["指标来源",d=>d.metrics?.source || (d.logs.stdout.samples.length?"日志采样":"—")],
    ["划分",d=>latest(d).split || "未声明"]
  ];
  const names=new Set(details.flatMap(d=>Object.keys(latest(d)).filter(k=>typeof latest(d)[k]==="number")));
  for (const key of names) rows.push([key,d=>metricLabel(latest(d)[key])]);
  return html`<header class="section-heading"><div><h2>并排对比</h2>
      <span class="micro">${details.length} 项</span></div>${link("runs","调整选择","settings")}</header>
    ${new Set(details.map(d=>[d.project, d.group,latest(d).split ?? ""].join("/"))).size>1 &&
      note("所选实验的项目、分组或数据划分不同，指标可能无法直接比较。","warn")}
    <div class="panel table-wrap"><table class="compare"><thead><tr><th>记录项</th>
      ${details.map(d=>html`<th>${d.project}<br>${link("detail/"+d.run,short(d.run))}</th>`)}
    </tr></thead><tbody>${rows.map(([name,get])=>html`<tr><th>${name}</th>
      ${details.map(d=>html`<td>${get(d)}</td>`)}</tr>`)}</tbody></table></div>
    <section class="section">${charts(details)}</section>`;
}
