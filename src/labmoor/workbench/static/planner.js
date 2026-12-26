import {LocalError} from "./api.js";
import {
  button, empty, hash, html, icon, link, note, option, pairRow, short, stamp, status, time, zone
} from "./common.js";
import {open} from "./dialogs.js";

/** @param {LocalProject[]} projects @param {string} id */
export function projectName(projects,id) {
  return projects.find(p=>p.id===id)?.name || "登记 "+short(id);
}

/** @param {LocalProject[]} projects @param {string} selected */
function choices(projects,selected) {
  return projects.map(p=>option(p.id,p.name+" · "+short(p.id,8),selected));
}

/** @param {LocalProject[]} projects @param {string} scope */
export function projectFilter(projects,scope) {
  return html`<label class="local-filter">项目
    <select id="local-project" aria-label="筛选登记项目">${option("","全部登记",scope)}
      ${choices(projects,scope)}</select></label>`;
}

/** @param {LocalProject[]} projects */
export function registrations(projects) {
  return html`<section class="local-split">
    <form class="panel form-block" id="registration">
      <h2>登记合成项目</h2>
      <p>仅使用随包的 CPU 分类程序和生成数据。登记保存项目名称和程序指纹，不读取外部目录。</p>
      <label>项目名称
        <input name="name" required maxlength="48" placeholder="例如 分类基线" autocomplete="off">
        <span class="sub">用中文、字母、数字、空格或 ._-；不要填写路径或私密信息。</span>
      </label>
      <button type="submit" class="btn primary">${icon("plus")}登记项目</button>
    </form>
    <section class="panel">
      <header class="panel-heading"><h2>已登记项目</h2><span class="muted">${projects.length} 个</span></header>
      ${projects.length?html`<ul class="local-list">${projects.map(p=>html`
        <li>
          <div class="spread"><strong>${p.name}</strong>${hash(p.id)}</div>
          <div class="inline micro">内置程序 ${hash(p.source)} · ${time(p.created,true)}</div>
          <div class="actions">
            ${button("new-in","新建实验","plus","small",p.id)}
            ${button("view-plans","计划","","small subtle",p.id)}
            ${button("view-tasks","任务","","small subtle",p.id)}
          </div>
        </li>`)}</ul>`:
        empty("还没有项目","用本机合成数据建立第一个实验组，无需连接研究节点。","source")}
    </section></section>`;
}

/** @param {number} n */
export const rate=n=>String(n/1000);

/** @param {HTMLFormElement} form @param {string} field */
export function input(form,field) {
  return String(new FormData(form).get(field) ?? "").trim();
}

/** Parse exact decimal thousandths. Admission, quota and uniqueness are server decisions.
 * @param {string} value @param {boolean} [lr] */
function numbers(value,lr=false) {
  return value.split(/[,，]/).map(item=>{
    const part=item.trim();
    if (!lr && /^\d{1,6}$/.test(part)) return Number(part);
    if (lr && /^(?:0?\.\d{1,3}|[01](?:\.\d{1,3})?)$/.test(part)) {
      const [whole,fraction=""]=part.split(".");
      return 1000*Number(whole)+Number(fraction.padEnd(3,"0"));
    }
    throw new LocalError(lr?"INVALID_DECIMAL_LIST":"INVALID_SEED_LIST");
  });
}

/** @param {HTMLFormElement} form @returns {LocalGrid} */
export function readGrid(form) {
  const after=input(form,"after");
  return {project:input(form,"project"),seeds:numbers(input(form,"seeds")),
    rates:numbers(input(form,"rates"),true),epochs:Number(input(form,"epochs")),
    priority:Number(input(form,"priority")),...(after?{after}:{})};
}

/** @param {HTMLFormElement} form @param {LocalProject[]} projects */
export function gridSummary(form,projects) {
  const project=projects.find(p=>p.id===input(form,"project"));
  if (!project) return note("请选择已登记的合成项目。","warn");
  try {
    const grid=readGrid(form);
    return html`<h2>参数组合</h2>
      <div class="local-total"><strong>${grid.rates.length*grid.seeds.length}</strong> 个变体</div>
      <p>${grid.seeds.length} 个种子 × ${grid.rates.length} 档学习率</p>
      <dl class="facts">
        ${pairRow("项目",project.name)}
        ${pairRow("登记",hash(project.id))}
        ${pairRow("内置程序",hash(project.source))}
        ${pairRow("执行目标","本机 CPU · 合成分类")}
        ${pairRow("每项轮数",grid.epochs || "—")}
        ${pairRow("前置任务",grid.after?short(grid.after):"无")}
      </dl>
      <p class="micro">保存后由控制器校验并生成不可变计划。批准和入队分别操作。</p>`;
  } catch {
    return note("多个值请用逗号分隔，学习率最多三位小数。","warn");
  }
}

/** @param {LocalProject[]} projects @param {string} scope @param {LocalGrid|null} seed */
export function editor(projects,scope,seed) {
  if (!projects.length) return registrations(projects);
  return html`<div class="local-split">
    <form class="panel" id="local-grid">
      <section class="form-block">
        <header class="form-heading"><h2>本机分类实验</h2>
          <span class="micro">内置程序 · 合成数据</span></header>
        <label>登记项目<select name="project" required>${choices(projects,seed?.project || scope)}</select></label>
        <div class="fields">
          <label>随机种子
            <input name="seeds" value="${seed?.seeds.join(", ") || "7, 11, 13"}" required maxlength="90" autocomplete="off">
            <span class="sub">0–999999，最多 8 个，不重复</span>
          </label>
          <label>学习率
            <input name="rates" value="${seed?.rates.map(rate).join(", ") || "0.05, 0.1"}" required maxlength="48" autocomplete="off">
            <span class="sub">0.001–1，最多 4 档，精确到千分位</span>
          </label>
          <label>训练轮数（epoch）
            <input name="epochs" type="number" min="1" max="200" required value="${seed?.epochs ?? 40}">
            <span class="sub">每项 1–200 轮</span>
          </label>
          <label>队列优先级
            <input name="priority" type="number" min="0" max="9" required value="${seed?.priority ?? 5}">
            <span class="sub">0–9，数值越高越优先</span>
          </label>
        </div>
        <label>前置任务 ID <span class="hint">选填，同一项目</span>
          <input name="after" pattern="[a-f0-9]{32}" value="${seed?.after || ""}" maxlength="32"
            autocomplete="off" placeholder="从任务详情复制，或留空">
          <span class="sub">前置任务成功后才能开始。不会载入其检查点。</span>
        </label>
      </section>
      <div class="form-actions">
        <span class="micro">用逗号分隔，每份计划最多 16 项</span>
        <button type="submit" class="btn primary">${icon("check")}保存草稿</button>
      </div>
    </form>
    <aside class="panel pad" id="grid-summary" aria-live="polite"></aside>
  </div>`;
}

/** @param {LocalContinuation} source @param {boolean} [inDialog] */
export function lineage(source,inDialog=false) {
  return html`<section class="local-lineage">
    <div class="spread">
      <h3>续训来源 · 第 ${source.epoch} 轮</h3>
      ${inDialog?hash(source.task):link("task/"+source.task,"原任务 "+short(source.task),"back")}
    </div>
    <dl class="facts">
      ${pairRow("原 Run",hash(source.run))}
      ${pairRow("原 Attempt",hash(source.attempt))}
      ${pairRow("原计划摘要",hash(source.plan))}
      ${pairRow("原检查点",hash(source.checkpoint))}
      ${pairRow("原逐轮记录",hash(source.series))}
    </dl>
  </section>`;
}

/** @param {LocalProject[]} projects @param {LocalTrace} trace */
export async function continueDraft(projects,trace) {
  const t=trace.task;
  if (!trace.can_continue || !trace.checkpoint) throw new LocalError(trace.continuation_reason || "CHECKPOINT_MISSING");
  const decision=open("从检查点续训",html`
    <p>从原任务第 ${t.epoch} 轮的检查点继续，沿用原种子、学习率和训练记录。原任务保持不变。</p>
    <dl class="facts">
      ${pairRow("项目",projectName(projects,t.project))}
      ${pairRow("原任务",hash(t.id))}
      ${pairRow("种子 / 学习率",t.seed+" / "+rate(t.rate))}
      ${pairRow("检查点",hash(trace.checkpoint))}
    </dl>
    <div class="dialog-fields local-continue">
      <label>目标总轮数
        <input id="continue-epochs" type="number" min="${t.epoch+1}" max="200" required
          value="${Math.min(200,t.epoch+10)}" aria-describedby="continue-range">
        <span class="micro" id="continue-range">含已完成的 ${t.epoch} 轮</span>
      </label>
      <label>队列优先级
        <input id="continue-priority" type="number" min="0" max="9" required value="${t.priority}">
        <span class="micro">${t.dispatch && t.priority!==t.dispatch.priority?
          "默认沿用审批值 "+t.priority+"，原任务调度为 "+t.dispatch.priority:"0–9，数值越高越优先"}</span>
      </label>
    </div>
    <output id="continue-total" for="continue-epochs" class="local-remainder"></output>
    ${note("仅保存一份续训草稿。需要操作员另行批准和入队，使用新的 Run 和 Attempt。")}
  `,"保存续训草稿");
  const target=document.getElementById("continue-epochs");
  const priority=document.getElementById("continue-priority");
  const added=document.getElementById("continue-total");
  if (!(target instanceof HTMLInputElement && priority instanceof HTMLInputElement && added)) return null;
  const update=()=>{added.textContent=target.validity.valid?
    "从第 "+(t.epoch+1)+" 轮开始，新增 "+(target.valueAsNumber-t.epoch)+" 轮。":
    "请输入 "+(t.epoch+1)+" 至 200 的整数。";};
  target.oninput=update;
  update();
  if (!await decision) return null;
  return {task:t.id,epochs:target.valueAsNumber,priority:priority.valueAsNumber};
}

/** @param {LocalPlan} plan */
const expired=plan=>!!plan.expires && Date.parse(plan.expires)<=Date.now();

const reviewReasons={
  RUNTIME_UNVERIFIED:"旧计划没有记录可核验的运行环境。请复制参数重建草稿，从第 1 轮训练，并重新审阅。",
  RUNTIME_CHANGED:"运行环境已改变。请核对环境，复制参数重建草稿并重新审阅。",
  INPUT_CHANGED:"内置程序已改变。请重新登记项目，核对参数后另建草稿。"
};

/** @param {LocalPlan} plan */
export function planVerb(plan) {
  if (plan.state==="CONSUMED") return "计划详情";
  if (plan.review_blocker) return "查看原因";
  if (plan.state==="DRAFT") return "审阅计划";
  if (plan.state==="APPROVED") return expired(plan)?"重新审阅":"核对并入队";
  return "计划详情";
}

/** @param {LocalPlan} plan */
function planState(plan) {
  if (plan.review_blocker && plan.state!=="CONSUMED") return status("BLOCKED","需重新准备");
  if (plan.state==="DRAFT") return status("DRAFT","待审阅");
  if (plan.state==="CONSUMED") return status("SUCCEEDED","已入队");
  if (expired(plan)) return status("EXPIRED","批准已过期");
  return status("READY","已批准 · 待入队");
}

/** @param {LocalProject[]} projects @param {LocalPlan[]} plans */
export function proposals(projects,plans,bound=false) {
  if (!plans.length) return html`<section class="panel">${empty("没有匹配的计划",
    "保存草稿后，可以核对本机参数、依赖和来源。","flask")}</section>`;
  return html`<section class="panel">
    <ul class="local-list local-plans">${plans.map(p=>html`<li>
      <div>
        <div class="inline"><strong>${projectName(projects,p.project)}</strong>
          ${hash(p.id)} ${planState(p)}</div>
        <p class="micro">${time(p.created,true)} · ${p.actor==="operator"?"操作员":"创建者 "+short(p.actor)}
          ${p.state==="APPROVED" && p.expires && html` · 批准至 ${time(p.expires,true)}`}</p>
      </div>
      <div>
        <strong>${p.continuation?"续训 · 第 "+(p.continuation.epoch+1)+"–"+p.epochs+" 轮":
          p.seeds.length*p.rates.length+" 个变体 · "+p.epochs+" 轮"} · 优先级 ${p.priority}</strong>
        <p class="micro">种子 ${p.seeds.join(", ")} · 学习率 ${p.rates.map(rate).join(", ")}</p>
        ${p.review_blocker && p.state!=="CONSUMED" &&
          html`<p class="micro local-blocked">${reviewReasons[p.review_blocker]}</p>`}
        ${p.continuation && link("task/"+p.continuation.task,"原任务 "+short(p.continuation.task),"back")}
      </div>
      <div class="actions">
        ${button("clone",p.review_blocker?"复制参数重建":p.continuation?"复制为普通草稿":"复制为新草稿",
          "copy",p.review_blocker?"small":"small subtle",p.id,
          false,"复制参数到新草稿，从第 1 轮开始训练")}
        ${bound && p.state==="APPROVED" && !p.review_blocker && !p.continuation && !expired(p) &&
          button("permit-plan","委托入队","shield","small subtle",p.id,false,"只委托此计划的入队权限")}
        ${button("inspect-plan",planVerb(p),"right",p.state==="CONSUMED" || p.review_blocker?"small":"small primary",p.id)}
      </div>
    </li>`)}</ul>
  </section>`;
}

/** @param {LocalPlan} p @param {LocalProject[]} projects
 * @returns {Promise<"approve"|"enqueue"|null>} */
export async function review(p,projects) {
  const renew=!p.review_blocker && p.state==="APPROVED" && expired(p);
  const draft=!p.review_blocker && (p.state==="DRAFT" || renew);
  const ready=!p.review_blocker && p.state==="APPROVED" && !renew;
  const ok=await open(renew?"重新审阅已过期计划":draft?"审阅本机计划":ready?"核对入队范围":"计划详情",html`
    <p>${p.continuation?"使用本机 CPU 从第 "+(p.continuation.epoch+1)+" 轮继续，新增 "+
      (p.epochs-p.continuation.epoch)+" 轮。原任务及检查点保留。":
      p.seeds.length*p.rates.length+" 个独立任务，均使用内置合成分类程序及本机 CPU。"}</p>
    ${p.review_blocker?note(reviewReasons[p.review_blocker],"warn"):
      draft?note(p.continuation?"仅操作员可将这份续训计划入队一次，Agent 无权执行续训。":
      "批准后，操作员或持本项目执行权限的 Agent 可在期限内将以上组合入队一次。","warn"):
      ready?note("确认后消耗本次批准。即使关闭工作台，控制器也会按队列状态调度。","warn"):
        note(p.continuation?"如需再次续训，请打开原任务，另存续训草稿。":"如需再次运行，请复制为新草稿并重新审阅。")}
    ${p.continuation && lineage(p.continuation,true)}
    <dl class="facts">
      ${pairRow("项目",projectName(projects,p.project))}
      ${pairRow("登记 / 计划",html`<span class="inline end">${hash(p.project)} / ${hash(p.id)}</span>`)}
      ${pairRow("创建者",p.actor==="operator"?"本机操作员":p.actor)}
      ${pairRow("随机种子",p.seeds.join(", "))}
      ${pairRow("学习率",p.rates.map(rate).join(", "))}
      ${pairRow("轮数 / 优先级",p.epochs+" 轮 / "+p.priority)}
      ${pairRow("前置任务",p.after || "无")}
      ${p.runtime && pairRow("运行环境摘要",hash(p.runtime))}
      ${pairRow("状态",planState(p))}
      ${p.expires && pairRow("批准至",stamp(p.expires,true)+" "+zone())}
    </dl>
    <p>内置程序 SHA-256</p><pre class="code-block">${p.source}</pre>
    <p>计划摘要</p><pre class="code-block confirm-digest">${p.digest}</pre>
    <details class="local-client"><summary>展开全部 ${p.seeds.length*p.rates.length} 个组合</summary>
    <div class="table-wrap"><table aria-label="批准的参数组合"><thead>
      <tr><th scope="col">种子</th><th scope="col">学习率</th><th scope="col">轮数</th></tr></thead>
      <tbody>${p.seeds.flatMap(s=>p.rates.map(r=>html`<tr><td>${s}</td><td>${rate(r)}</td><td>${p.epochs}</td></tr>`))}</tbody>
    </table></div></details>
  `,draft?"批准一次":ready?"确认入队":"","primary",
  draft?"允许按上列精确计划入队一次":ready?"确认在本机运行以上组合":"",
  ready?p.expires||"":"");
  return ok && draft?"approve":ok && ready?"enqueue":null;
}

/** @type {Record<LocalRole,string>} */
const roles={
  read:"只读",prepare:"准备草稿",execute:"执行已批准计划",submit:"仅此计划入队",report:"单份报告只读"
};

/** @type {Record<LocalRole,string>} */
const permissions={
  read:"查询此项目、计划、任务、事件和比较结果。",
  prepare:"除查询外，可在此项目创建待审草稿。没有审批和入队权限。",
  report:"可读取报告内的参数、随机种子、任务状态、逐轮指标和统计结果，并按种子配对分析。",
  submit:"可查询整个项目，只能将下列一份普通计划入队。不能起草、批准、续训或取消任务。",
  execute:"可查询、准备普通草稿，并在有效期内执行本项目已批准的普通计划。续训仅限操作员。"
};

/** @param {LocalProject[]} projects @param {string} scope @param {LocalGrant[]} grants
 * @param {boolean} [bound] @param {{index:number,more:boolean}} [page] */
export function delegation(projects,scope,grants,bound=false,page) {
  return html`<div class="local-split">
    <form class="panel form-block" id="delegate">
      <h2>${page?"签发项目权限":"签发限时权限"}</h2>
      <p>一个 Agent 使用一份授权。使用外部模型前，请先核对允许披露的数据。</p>
      ${page && html`<p class="local-scope-help">只共享一份报告？请在 ${link("reports","历史报告","box")}
        打开原报告，选择「核对共享范围」。</p>`}
      ${bound && html`<p class="micro">只想委托一份计划？请在 ${link("plans","草稿与审批","right")} 打开已批准的普通计划，选择「委托入队」。</p>`}
      ${projects.length?html`
        <label>登记项目<select name="project" required>
          ${option("","请明确选择登记项目",scope)}${choices(projects,scope)}</select></label>
        <label>访问范围<select name="role" required>
          ${Object.entries(roles).filter(([id])=>id==="read" || id==="prepare" || id==="execute")
            .map(([id,name])=>option(id,page && id==="read"?"项目只读":name,"read"))}
        </select></label>
        <p class="micro" id="role-help">${permissions.read}</p>
        <label>有效时长（分钟）
          <input type="number" name="minutes" required min="1" max="1440" value="15">
          <span class="sub">1–1440 分钟，默认 15 分钟，不自动续期</span>
        </label>
        <button type="submit" class="btn primary">${icon("shield")}核对权限</button>`:
        link("projects","先登记项目","source")}
      <details class="local-client"><summary>配置本机 stdio 客户端</summary>
        <p>指定此安装的程序和下列参数。替换 ROOT 与 ID 为本机合成根和授权引用。</p>
        <pre class="code-block">labmoor controller --home ROOT mcp --grant ID</pre>
        <p>只在受信账号下使用，避免将配置或项目资料发送给未核准的服务。</p>
      </details>
    </form>
    <section class="panel" id="grant-list" tabindex="-1">
      <header class="panel-heading"><h2>已签发的授权</h2>
        <span class="micro">${page?"本页 ":""}${grants.length} 份</span></header>
      ${page && html`<nav class="local-grant-pages" aria-label="授权分页">
        ${button("previous","上一页","back","small","",page.index===1)}
        <span class="micro">第 ${page.index} 页</span>
        ${button("next","下一页","right","small","",!page.more)}
      </nav>`}
      ${grants.length?html`<ul class="local-list">${grants.map(g=>{
        const active=!g.revoked && Date.parse(g.expires)>Date.now();
        return html`<li data-grant="${g.id}" data-role="${g.role}" tabindex="-1"><div class="spread">
            <strong>${projectName(projects,g.project)} · ${page && g.role==="read"?"项目只读":roles[g.role]}</strong>
            ${active?status("FRESH","可用"):g.revoked?status("ARCHIVED","已撤销"):status("EXPIRED")}
          </div><div class="inline micro">项目 ${hash(g.project)} · 授权引用 ${hash(g.id)}</div>
          ${g.permit && html`<div class="inline micro">仅计划 ${hash(g.permit.plan)} · 审批 #${g.permit.approval} · 摘要 ${hash(g.permit.digest)}</div>
            <p class="micro">可读取整个项目。该计划最多入队一次。</p>`}
          ${g.snapshot && html`<div class="local-grant-report">
            <div class="inline">${link("report/"+g.snapshot.report,"报告 "+short(g.snapshot.report),"box")}
              <span class="micro">SHA-256 ${hash(g.snapshot.sha256)}</span></div>
            <p class="micro">仅限这份封存结果。不能查看项目、任务标识、指标文件或新增实验。</p>
          </div>`}
          ${g.revoked && html`<span class="micro">撤销于 ${time(g.revoked,true)} <span data-zone>${zone()}</span></span>`}
          <div class="spread"><span class="micro">有效至 ${time(g.expires,true)} <span data-zone>${zone()}</span></span>
          ${active && button("revoke","撤销","","small danger",g.id)}</div>
        </li>`;
      })}</ul>`:empty("暂未签发权限","默认不向 Agent 分享实验记录。","shield")}
    </section>
  </div>`;
}

/** @param {string} role @returns {LocalProjectRole} */
export function grantRole(role) {
  if (role==="read" || role==="prepare" || role==="execute") return role;
  throw new LocalError("INVALID_ROLE");
}

/** @param {string} role */
export const roleHelp=role=>permissions[grantRole(role)];

/** @param {LocalProject} p @param {LocalProjectRole} role @param {number} seconds */
export function grantReview(p,role,seconds) {
  return open("核对 Agent 权限",html`
    <dl class="facts">
      ${pairRow("项目",p.name)}
      ${pairRow("登记 ID",p.id)}
      ${pairRow("权限",roles[role])}
      ${pairRow("时长",seconds/60+" 分钟")}
    </dl>
    <p>${permissions[role]}</p>
    ${note("该范围包括有效期内新建的实验。已读取的数据无法收回，同一系统账号下没有强隔离。","warn")}
  `,"签发授权","primary","我已核对项目、披露范围和有效期");
}

/** @param {LocalReport} report @param {LocalProject[]} projects @param {number} seconds */
export function shareReview(report,projects,seconds) {
  return open("核对单份报告授权",html`
    <p>${permissions.report}只授予读取权限，不能操作训练任务。</p>
    <dl class="facts">
      ${pairRow("登记项目",projectName(projects,report.project))}
      ${pairRow("报告 ID",html`<code class="local-grant-id">${report.id}</code>`)}
      ${pairRow("保存于",stamp(report.created,true)+" "+zone())}
      ${pairRow("封存内容",report.total+" 项 · "+report.rows+" 条逐轮记录")}
      ${pairRow("计入 / 缺失",report.n+" / "+report.missing)}
      ${pairRow("有效时长",seconds/60+" 分钟，不自动续期")}
    </dl>
    <p>完整报告 SHA-256</p><pre class="code-block confirm-digest">${report.sha256}</pre>
    <p>受托方按报告内编号查看样本。不会取得项目名称、任务标识、检查点、导入文件或后续实验。</p>
    ${note("只记录授权和撤销，不逐次记录读取。已披露的数据无法收回，同一系统账号下没有强隔离。","warn")}
  `,"签发只读授权","primary","我已核对这份报告、披露范围和有效期");
}

/** @param {LocalGrant} grant @param {LocalProject[]} projects */
export function revokeReview(grant,projects) {
  return open("撤销这份授权",html`
    <dl class="facts">
      ${pairRow("项目",projectName(projects,grant.project))}
      ${pairRow("权限",roles[grant.role])}
      ${pairRow("授权引用",html`<code class="local-grant-id">${grant.id}</code>`)}
      ${grant.permit && pairRow("限定计划",grant.permit.plan)}
      ${grant.snapshot && pairRow("报告 ID",html`<code class="local-grant-id">${grant.snapshot.report}</code>`)}
    </dl>
    ${grant.snapshot?html`<p>完整报告 SHA-256</p>
      <pre class="code-block confirm-digest">${grant.snapshot.sha256}</pre>
      <p>撤销后无法再凭此授权读取报告。已披露的数据无法收回，原报告与其他授权不受影响。</p>`:
      html`<p>撤销后，该 Agent 不能再凭此授权调用控制器。已入队的任务仍保留，其他授权不受影响。</p>`}
  `,"确认撤销","danger-solid");
}

/** @param {LocalPlan} p @param {LocalProject[]} projects */
export function permitReview(p,projects) {
  return open("委托此计划入队",html`
    <p>${permissions.submit}</p>
    <dl class="facts">
      ${pairRow("项目",projectName(projects,p.project))}
      ${pairRow("登记 / 计划",html`<span class="inline end">${hash(p.project)} / ${hash(p.id)}</span>`)}
      ${pairRow("工作量",p.seeds.length*p.rates.length+" 项 · 每项 "+p.epochs+" 轮")}
      ${pairRow("随机种子",p.seeds.join(", "))}
      ${pairRow("学习率",p.rates.map(rate).join(", "))}
      ${pairRow("优先级",String(p.priority))}
      ${pairRow("前置任务",p.after || "无")}
      ${p.expires && pairRow("最晚失效",stamp(p.expires,true)+" "+zone())}
    </dl>
    <p>计划摘要</p><pre class="code-block confirm-digest">${p.digest}</pre>
    ${note("本次只签发授权。操作员和其他有权入队的 Agent 仍能先消费同一份批准。授权随本次批准到期，已读取的数据无法收回。","warn")}
  `,"签发单计划授权","primary","我已核对此项目的读取范围、计划摘要和有效期",p.expires||"");
}
