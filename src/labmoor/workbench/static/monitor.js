import {
  button, empty, hash, html, icon, link, metricLabel, note, pairRow, percent, short, status, time, zone
} from "./common.js";
import {chart} from "./charts.js";
import {open} from "./dialogs.js";
import {projectName,rate} from "./planner.js";

/** @type {Record<ControllerMode,string>} */
const modes={RUNNING:"正常调度",PAUSED:"调度已暂停",DRAINING:"正在排空",STOPPING:"正在停止"};
/** @type {Record<string,string>} */
const reasons={
  CANCELLED_BY_OPERATOR:"操作员取消",DEPENDENCY_FAILED:"前置任务未成功",
  SERVICE_INTERRUPTED:"控制器中断",TIME_LIMIT:"超过时限",
  TRAINING_FAILED:"训练失败",INPUT_CHANGED:"输入已改变"
};

/** @param {string} code */
function reason(code) {
  return html`<span title="${code}">${reasons[code] || code}</span>`;
}
/** @type {Record<ControllerMode,string>} */
const stateNotes={
  RUNNING:"关闭页面后，已入队任务仍按本机计划执行。",
  PAUSED:"已开始的任务仍会执行，排队任务等待恢复调度。",
  DRAINING:"不再接受入队。处理完原有队列后暂停调度。",
  STOPPING:"等待当前任务结束。重新启动后再核对队列。"
};
/** @type {Record<ServiceOperation,[string,string]>} */
const decisions={
  pause:["暂停调度","暂停领取新任务，正在执行的任务将继续运行。"],
  resume:["恢复调度","控制器将继续领取已批准的本机任务。"],
  drain:["排空队列","拒绝新入队请求。继续执行已有队列，完成后暂停调度。"],
  stop:["停止服务","等待正在执行的本机任务结束，保留未开始的队列。所有客户端将断开。"]
};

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
    <p>不会更改独立研究控制器，也不会取消远端实验。</p>
  `,"确认"+title,operation==="stop"?"danger-solid":"primary");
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
        ${pairRow("会话角色","本机操作员")}
      </dl>
      <p>${stateNotes[health.mode]}</p>
      ${controls(health,true)}
    </article>
    <article class="panel pad local-help">
      <h2>重新打开工作台</h2>
      <p>使用安装目录里的启动器，或在本机终端运行下列命令。将 ROOT 替换为此合成控制根。</p>
      <pre class="code-block">labmoor controller --home ROOT status
labmoor controller --home ROOT open</pre>
      <p>服务已停止时，先启动同一控制根。</p>
      <pre class="code-block">labmoor controller --home ROOT start</pre>
      <p>重新配对会撤销原标签页的访问。控制器和 MCP 客户端独立运行，关闭浏览器不会终止它们。</p>
      <p>此根只运行随包的合成 CPU 程序。原项目请继续从原启动器进入，勿复制活动台账。</p>
    </article>
  </section>`;
}

/** @param {LocalTask} task */
function taskStatus(task) {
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
  if (!tasks.length) return empty("没有匹配的任务","批准计划并入队后，可在此查看各项进度和训练曲线。","list");
  return html`<ul class="local-tasks">
    ${tasks.map(t=>html`<li data-job="${t.id}">
      <div class="local-job">
        ${selected && html`<input type="checkbox" name="compare-local" value="${t.id}"
          aria-label="选择任务 ${short(t.id)} 比较" ${selected.some(s=>s.id===t.id)?"checked":""}>`}
        <div>
          <a class="run-link" href="#task/${t.id}">${projectName(projects,t.project)} · ${short(t.id,8)}</a>
          <p class="micro">种子 ${t.seed} · 学习率 ${rate(t.rate)} · 优先级 ${t.priority}</p>
        </div>
      </div>
      <div class="local-condition">${taskStatus(t)}
        <span class="sub">${t.reason?reason(t.reason):(t.after?"依赖 "+short(t.after):time(t.updated))}</span>
      </div>
      ${progress(t)}
      <div class="local-score"><strong>${percent(t.metrics?.accuracy)}</strong><span class="sub">验证准确率</span></div>
      <div class="actions end">
        ${selected && cancellable(t) && button("cancel","取消","","small danger",t.id)}
        ${link("task/"+t.id,"详情","right","btn small")}
      </div>
    </li>`)}
  </ul>`;
}

/** @param {LocalHealth} h @param {LocalProject[]} projects @param {LocalTask[]} tasks
 * @param {LocalPlan[]} plans */
export function overview(h,projects,tasks,plans) {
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
        <header class="panel-heading"><h2>最近计划</h2>${link("plans","审阅与入队","right")}</header>
        ${plans.length?html`<ul class="local-list">${plans.map(p=>html`<li>
          <div class="spread"><strong>${projectName(projects,p.project)}</strong>${hash(p.id)}</div>
          <div class="spread"><span class="micro">${p.seeds.length*p.rates.length} 项 · ${p.epochs} 轮 · ${time(p.created)}</span>
            ${button("inspect-plan",p.state==="DRAFT"?"审阅计划":"计划详情","right","small",p.id)}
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

/** @param {LocalTask[]} selected */
export function basket(selected) {
  if (!selected.length) return html`<span class="micro">勾选同一项目的任务比较，最多 16 项。</span>`;
  return html`<div class="actions">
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

/** @param {LocalPoint[]} points */
function measurements(points) {
  return html`<section class="panel section sample-table">
    <header class="panel-heading"><h2>逐轮记录</h2>
      <div class="actions">
        ${button("export-csv","导出 CSV","down","small")}
        ${button("export-trace","导出 JSON","down","small")}
      </div>
    </header>
    <div class="table-wrap" tabindex="0" role="region" aria-label="逐轮指标原值">
      <table><thead><tr><th scope="col">epoch</th>
        ${metrics.map(([key,label])=>html`<th scope="col">${label}<span class="sub">${key}</span></th>`)}
        <th scope="col">学习率</th><th scope="col">累计训练样本</th>
      </tr></thead><tbody>
        ${points.map(point=>html`<tr>
          <th scope="row">${point.epoch}</th>
          ${metrics.map(([key])=>html`<td>${point[key]}</td>`)}
          <td>${point.lr}</td><td>${point.samples}</td>
        </tr>`)}
      </tbody></table>
    </div>
  </section>`;
}

/** @param {LocalPoint} point */
export function sample(point) {
  return open("第 "+point.epoch+" 轮 · 原始记录",html`<dl class="facts">
    ${metrics.map(([key,label])=>pairRow(label,point[key]))}
    ${pairRow("学习率",point.lr)}
    ${pairRow("累计训练样本",point.samples)}
  </dl>`);
}

/** @param {LocalProject[]} projects @param {LocalTrace} trace */
export function detail(projects,trace) {
  const t=trace.task;
  const series=[{name:"本机 CPU",values:trace.points,color:"#0a8074"}];
  return html`<section class="panel pad">
    <div class="spread">
      <div>
        <div class="inline"><h2>${projectName(projects,t.project)}</h2>${taskStatus(t)}</div>
        <p class="micro">种子 ${t.seed} · 学习率 ${rate(t.rate)} · 优先级 ${t.priority}</p>
      </div>
      <div class="actions">
        ${button("clone-task","复制参数","copy","small")}
        ${button("depend","设为前置任务","plus","small")}
        ${cancellable(t) && button("cancel","请求取消","stop","danger small",t.id)}
      </div>
    </div>
    ${progress(t)}
    ${t.reason && note((reasons[t.reason] || "控制器记录的原因")+" · "+t.reason,"warn")}
    ${t.state==="CANCEL_REQUESTED" && note("正在等待执行方确认。请刷新核对最终结果。","warn")}
    ${t.state==="INTERRUPTED" && note("未取得完整终态。控制器不会自动重投，重新运行需另建计划。","warn")}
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
        ${pairRow("前置任务",t.after?link("task/"+t.after,short(t.after),"right"):"无")}
        ${pairRow("检查点 SHA-256",trace.checkpoint?hash(trace.checkpoint):"暂无封存摘要")}
      </dl>
    </div>
  </section>
  ${trace.points.length?html`<section class="section">
    <header class="section-heading"><div><h2>训练曲线</h2>
      <span class="micro">已读取 ${trace.points.length} 轮 · 选择采样点可核对原值</span></div>
    </header>
    <div class="chart-grid">
      ${metrics.map(([key,label])=>chart(series,key,label))}
    </div>
  </section>
  ${measurements(trace.points)}`:html`<div class="panel section">
    ${empty("尚无逐轮记录","等待执行后读取。任务状态、控制器连接和指标可用性分别显示。","chart")}
  </div>`}`;
}

/** @type {Record<string,string>} */
const warnings={
  INCOMPLETE:"部分任务缺少成功终态或完整指标，未纳入统计。",
  SINGLE_SEED:"部分组只有一个有效种子，无法估计组内标准差。",
  DIFFERENT_EPOCHS:"训练轮数不同，比较时请核对每组设置。",
  UNPAIRED_SEEDS:"各组使用的种子不完全一致，不能按配对试验解释。"
};

/** @param {LocalProject[]} projects @param {LocalComparison} report @param {LocalTask[]} selected */
export function results(projects,report,selected) {
  return html`<section class="panel pad">
    <div class="spread">
      <h2>${projectName(projects,report.project)} · ${report.groups.length} 组参数</h2>
      ${button("export-report","导出报告 JSON","down","small")}
    </div>
    <p>所选 ${report.total} 项中有 ${report.n} 项计入，${report.missing} 项缺失。
      仅统计成功任务最后一轮。样本量来自内置合成数据，每轮训练 ${report.training_samples} 例、验证 ${report.validation_samples} 例。</p>
    <div class="inline micro">程序 ${hash(report.source)} · 证据 ${hash(report.evidence)} · ${report.format}</div>
    <div class="local-warnings">${report.warnings.map(w=>note(warnings[w] || w,"warn"))}</div>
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
  </section>
  <section class="panel section">
    <header class="panel-heading"><h2>来源任务</h2>${link("tasks","调整选择","back")}</header>
    <ul class="local-list">${selected.map(t=>html`<li><div class="spread">
      ${link("task/"+t.id,short(t.id),"flask")}
      <span>种子 ${t.seed} · 学习率 ${rate(t.rate)} · ${t.epochs} 轮</span>
      ${button("unselect","从对比移除","close","small subtle",t.id)}
    </div></li>`)}</ul>
  </section>`;
}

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
          <td>${time(e.at,true)}</td><td><code>${e.kind}</code></td><td>${e.state || "—"}</td>
          <td>${e.project?projectName(projects,e.project):"—"}</td>
          <td>${e.task?link("task/"+e.task,short(e.task),"right"):"—"}</td>
          <td>${e.actor && /^[0-9a-f]{32}$/.test(e.actor)?hash(e.actor):e.actor || "—"}</td>
        </tr>`)}
      </tbody></table>
    </div>`:empty("当前范围没有后续事件","返回上一页或重新读取台账。","log")}
  </section>`;
}
