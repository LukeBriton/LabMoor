import {
  budgetBytes, button, bytes, empty, explain, gpuName, hash, html, icon, link, mib, nodeName, note,
  option, pairRow, placement, status, time
} from "./common.js";
import {LocalError} from "./api.js";
import {ancestry,shortcuts,sourceChoice} from "./templates.js";

/** @param {Dashboard} data @param {string} [name] @returns {Settings} */
export function initial(data,name="") {
  const project=data.projects.find(p=>p.name===name) || data.projects[0];
  const files=project?.files || [];
  const entries=files.filter(f=>f.endsWith(".py"));
  return {...structuredClone(data.defaults), project:project?.name || "",
    group:project?.name || "", files:[...files], entry:entries.length===1?entries[0]:"",
    hosts:data.nodes.filter(n=>n.configured || (n.registration && !data.nodes.some(r=>r.configured))).map(n=>n.key)};
}

/** @param {string} title @param {string} key @param {number} value @param {number} min
 * @param {number} max @param {string} unit @param {number} [step] */
function amount(title,key,value,min,max,unit,step=1) {
  return html`<label>${title}<span class="field-unit"><input type="number" name="${key}"
    value="${value}" min="${min}" max="${max}" step="${step}" required>
    <span>${unit}</span></span></label>`;
}

/** @param {string} index @param {string} name @param {string} [hint] */
function heading(index,name,hint="") {
  return html`<div class="form-heading"><span>${index}</span><h3>${name}</h3>
    ${hint && html`<span class="micro">${hint}</span>`}</div>`;
}

/** @param {string|null} key @param {string[]} keys @param {string} kind @param {boolean} [paused] */
function unavailable(key,keys,kind,paused=false) {
  return key && !keys.includes(key) &&
    html`<option value="${key}" data-missing selected>${kind}${paused?"待核实":"已失效，请重新选择"}</option>`;
}

/** @param {Dashboard} data @param {Settings} s @param {SourceSelection|null} base */
function inputs(data,s,base) {
  const paused=data.nodes.some(n=>n.error==="IDENTITY_UNVERIFIED");
  const envs=Array.from(new Set(data.nodes.flatMap(n=>n.environments.map(e=>e.name))));
  const known=data.nodes.flatMap(n=>n.resources.map(r=>r.name));
  const inactive=Array.from(new Set(data.nodes.flatMap(n=>
    n.registration?.environments.map(e=>e.name) || []))).filter(key=>!envs.includes(key));
  const offline=data.nodes.flatMap(n=>n.registration?.resources || []);
  const resources=Array.from(new Set([...known,...offline,...s.references.map(r=>r.name)]));
  const capacity=data.compatibility.research;
  const project=data.projects.find(p=>p.name===s.project);
  const allowed=project?.files || [];
  const locked=base?.mode==="frozen";
  const files=locked?s.files:Array.from(new Set([...allowed,...s.files]));
  return html`<section class="form-block">
    ${heading("01","项目与源码","不可变快照")}
    <div class="fields">
      <label>已登记项目<select name="project" required>
        ${unavailable(s.project,data.projects.map(p=>p.name),"项目")}
        ${data.projects.map(p=>option(p.name,p.name,s.project))}</select></label>
      <label>实验组<input name="group" required maxlength="48" value="${s.group}"
        pattern="[A-Za-z0-9][A-Za-z0-9_\\-]{0,47}" title="英文、数字、短横线或下划线"></label>
    </div>
    <label>实验说明（可选）<input name="description" maxlength="240" value="${s.description || ""}"
      placeholder="例如 比较冻结编码器与全量微调，观察验证集 UAR"></label>
    <label>数据集标签（可选）<input name="dataset_label" maxlength="96" value="${s.dataset_label || ""}"
      placeholder="例如 语音分类 · 第三折 · 测试集"></label>
    <p class="micro form-foot">随本地计划保存，供审核与跟踪使用。标签不参与远端数据绑定。请勿填写隐私、路径或凭据。</p>
    ${sourceChoice(base)}
    <details class="snapshot-select" open>
      <summary>快照文件 <span class="micro" id="file-count" aria-live="polite">已选 ${s.files.length} / ${files.length}</span></summary>
      ${files.length>4 && html`<div class="file-tools">
        <label class="search">${icon("search",16)}
          <input id="file-filter" type="search" aria-label="筛选快照文件" maxlength="180" placeholder="按目录或文件名筛选"></label>
        ${!locked && html`<div class="inline">
          ${button("pick-files","选中匹配项","","small")}
          ${button("unpick-files","取消匹配项","","small subtle")}</div>`}
      </div>`}
      <div class="file-picks">${files.map(f=>html`<label class="check"><input type="checkbox"
        name="files" value="${f}" ${s.files.includes(f)?"checked":""} ${locked?"disabled":""}
        ${!locked && !allowed.includes(f)?"data-missing":""}><code>${f}</code>
        ${!locked && !allowed.includes(f) && html`<span class="danger-text">已移出登记</span>`}</label>`)}</div>
      <p class="micro" id="no-file-match" hidden>没有匹配项。更改筛选词不会改变选择。</p>
      ${project && !locked && html`<div class="actions">
        ${button("working-selected","核对已选文件","source","small",project.name)}
        <span class="micro">只读本机，按所选文件计算快照</span></div>`}
    </details>
    <label>Python 入口<select name="entry" required aria-describedby="entry-hint">
      ${option("","选择 .py 文件",s.entry)}
      ${unavailable(s.entry,files,"入口")}
      ${files.filter(f=>f.endsWith(".py")).map(f=>option(f,f,s.entry))}</select></label>
    <p id="entry-hint" class="form-foot danger-text" role="status" hidden></p>
    <label>启动参数 <span class="hint">每行一个 argv 项，空格按原样保留</span>
      <textarea class="mono" name="argv" rows="4" placeholder="--epochs&#10;20">${s.argv.join("\n")}</textarea>
    </label>
    <div class="argument-tools">
      ${button("edit-arguments","逐项编辑参数","list","small")}
      <span class="micro">不解析 shell 或引号。配置文件随快照选择。请勿填入凭据、地址或私有路径。</span>
    </div>
  </section>
  <section class="form-block">
    ${heading("02","环境与远端输入")}
    <div class="fields">
      <label>既有环境<select name="environment">
        ${option("","系统 Python · 仅 CPU",s.environment || "")}
        ${unavailable(s.environment,[...envs,...inactive],paused?s.environment+" · 环境":"环境",paused)}
        ${envs.map(name=>option(name,name,s.environment || ""))}
        ${inactive.map(name=>html`<option value="${name}" data-paused ${s.environment===name?"selected":""}>
          ${name} · 环境待核实（离线草稿）</option>`)}
      </select></label>
      <label>启动前导入模块 <span class="hint">逗号分隔</span>
        <input name="imports" value="${s.imports.join(", ")}" placeholder="torch"></label>
    </div>
    <label class="check"><input type="checkbox" name="libraries" ${s.libraries?"checked":""}>
      将该前缀的 lib 加入动态库搜索路径</label>
    ${resources.length ? html`<div class="reference-picker">
      <div class="spread"><strong>数据集与模型</strong>
        <span class="micro" id="reference-count" role="status" data-limit="${capacity.references_per_experiment}"></span></div>
      ${resources.length>capacity.references_per_experiment && html`<div class="file-tools">
        <label class="search">${icon("search",16)}
          <input id="reference-filter" type="search" aria-label="筛选远端输入" maxlength="48"
            placeholder="按资源别名筛选" autocomplete="off" spellcheck="false"></label>
        <label class="check"><input type="checkbox" id="reference-selected">只看已选</label>
      </div>
      <p class="micro">筛选不改变选择。每台可登记 ${capacity.resource_directories_per_host} 个目录，同名输入在不同节点分别核验。</p>`}
      <div class="resource-picks" role="group" aria-label="远端输入目录">
      ${resources.map(name=>{
        const selected=s.references.find(r=>r.name===name)?.kind || "";
        return html`<label><span>${icon("source",15)} ${name}
            ${!known.includes(name) && html`<span class="danger-text">${paused?"引用待核实":"引用已失效"}</span>`}</span>
          <select name="resource.${name}" aria-label="引用 ${name}">
            ${option("","不使用",selected)}
            ${known.includes(name)?[option("dataset","数据集",selected),option("model","模型",selected)]:
              offline.includes(name)?["dataset","model"].map(v=>html`<option value="${v}" data-paused
                ${v===selected?"selected":""}>${v==="dataset"?"数据集":"模型"} · 离线</option>`):
              unavailable(selected,[],selected==="model"?"模型":"数据集",paused)}
          </select></label>`;
      })}
      </div>
      <p class="micro" id="no-reference-match" hidden>没有匹配项，请尝试其他别名或取消「只看已选」。</p>
    </div>`:note(paused?"当前没有可核实的远端输入。暂停节点的资源已隐藏。":
       "还没有登记远端资源。可以使用只依赖源码快照的项目。")}
    <p class="micro form-foot">引用既有目录，按 LABMOOR_DATASET_ 或 LABMOOR_MODEL_ 加大写别名注入。训练代码须遵守只读约定。</p>
  </section>`;
}

/** @param {number} i */
function pinName(i) {
  return i===0?"gpu_uuid":i===1?"gpu_second":"gpu_slot_"+i;
}

/** @param {Dashboard} data @param {Settings} s */
function resources(data,s) {
  const {limits,gpu_per_run}=data.compatibility.research;
  const selected=s.gpu_count>0;
  const pins=Array.isArray(s.gpu_uuid)?s.gpu_uuid:[s.gpu_uuid,null];
  const hosts=data.nodes.map(n=>n.key);
  const paused=data.nodes.some(n=>n.error==="IDENTITY_UNVERIFIED");
  const cards=data.nodes.flatMap(n=>n.cards.map(g=>g.key));
  return html`<section class="form-block">
    ${heading("03","资源与候选节点","单进程 · 本机上限 "+limits.gpu_count+" 张物理卡")}
    <div class="fields">
      <label>计算设备<select name="gpu_count">
        ${option("0","CPU",String(s.gpu_count))}
        ${Array.from({length:gpu_per_run},(_,i)=>i+1).filter(k=>k<=limits.gpu_count || k===s.gpu_count).map(k=>
          option(String(k),(k===1?"单卡":k===2?"双卡":k+" 卡")+" GPU / CUDA"+(k>limits.gpu_count?" · 超出上限":""),String(s.gpu_count)))}
      </select></label>
      <label>优先节点<select name="preferred_host">
        ${option("","按资源排序",s.preferred_host || "")}
        ${unavailable(s.preferred_host,hosts,"节点")}
        ${data.nodes.map(n=>n.error==="IDENTITY_UNVERIFIED"?
          html`<option value="${n.key}" data-paused ${s.preferred_host===n.key?"selected":n.registration?"":"disabled"}>
            ${nodeName(data,n.key)} · 暂停</option>`:option(n.key,nodeName(data,n.key),s.preferred_host || ""))}
      </select></label>
    </div>
    <div class="fields" id="gpu-fields" ${!selected?"hidden":""}>
      ${Array.from({length:gpu_per_run},(_,i)=>html`<label id="gpu-binding-${i}" ${i>=s.gpu_count?"hidden":""}>绑定物理显卡 · cuda:${i}
        <select name="${pinName(i)}">
          ${option("","由控制端选择",pins[i] || "")}
          ${unavailable(pins[i],cards,"物理显卡",paused)}
          ${data.nodes.flatMap(n=>n.cards.map(g=>option(g.key,nodeName(data,n.key)+" / "+gpuName(g),pins[i] || "")))}
        </select></label>`)}
      ${amount("每卡显存预算（含余量）","min_free_mib",s.min_free_mib || 4096,1,limits.min_free_mib,"MiB")}
    </div>
    <p class="micro form-foot" id="dual-policy" ${s.gpu_count>1?"":"hidden"}>双卡需要 research-3.4 或更新版本，三至八卡需要 research-3.5。可以全部自动选择，或按顺序绑定同一节点的不同显卡。单卡脚本不会自动并行。</p>
    <div class="fields triple">
      ${amount("CPU 核数","cpu",s.cpu,1,limits.cpu,"核")}
      ${amount("主机内存","memory_mib",s.memory_mib,64,limits.memory_mib,"MiB")}
      ${amount("时限","seconds",s.seconds,limits.seconds?1:0,limits.seconds || Number.MAX_SAFE_INTEGER,"秒")}
    </div>
    <p class="micro form-foot">主机内存上限 ${mib(limits.memory_mib)}，超过 8 GiB 需要 research-3.5。旧节点可保留草稿。
      ${limits.seconds?"时限须在 1 至 "+limits.seconds+" 秒之间。":"时限填 0 表示不限时，填正整数会在到期时请求停止。"}不限时或超过 7,200 秒需要 research-3.3 或更新版本。
      在本机「LabMoor 资源上限」调整后刷新页面。</p>
    <p class="micro form-foot" ${!selected?"hidden":""} id="gpu-policy">请按显存峰值加余量填写。利用率上限为 ${limits.gpu_utilization}%，共用本控制器已核实预留时为 ${limits.shared_utilization}%。3.5 可调到 100%，旧节点仍受原限制。显存足够时也可能争用算力。</p>
    <fieldset><legend>候选节点</legend>
      <div class="host-picks">${data.nodes.map(n=>html`<div>
        <label class="check"><input type="checkbox" name="hosts" value="${n.key}"
          ${s.hosts.includes(n.key)?"checked":""} ${n.error==="IDENTITY_UNVERIFIED"?"data-paused":""}
          ${n.configured || n.registration?"":s.hosts.includes(n.key)?"data-missing":"disabled"}>
          ${nodeName(data,n.key)}</label>
        ${n.error==="IDENTITY_UNVERIFIED"?html`${status("UNCERTAIN","身份待核实")}
          ${link("nodes/"+n.key,"核对连接","right","text-link small")}`:html`
          <span data-state="${n.key}">${status(n.state)}</span>
          <span class="micro">${n.cpu==null?"核数未知":n.cpu+" 逻辑核"} · ${n.cards.length?n.cards.length+" 张卡":"无显卡观测"}
            ${n.runner?.max_cpu && n.runner.max_cpu<data.compatibility.research.max_cpu?" · 每项最多 "+n.runner.max_cpu+" 核":""}
            ${n.runner?.max_memory_mib?" · 单作业 "+mib(n.runner.max_memory_mib)+" 以内":""}
            ${n.runner?.max_gpu && n.runner.max_gpu>2?" · 最多 "+n.runner.max_gpu+" 张卡":n.runner?.max_gpu===2?" · 可申请双卡":n.runner?.max_gpu===1?" · 仅单卡":""}
            ${n.runner?.max_seconds?" · 最多 "+n.runner.max_seconds+" 秒":""}</span>
          ${button("refresh","刷新","refresh","subtle small",n.key,!n.configured)}`}
      </div>`)}
      ${s.hosts.filter(key=>!hosts.includes(key)).map(key=>html`<div>
        <label class="check danger-text"><input type="checkbox" name="hosts" value="${key}"
          data-missing checked>${nodeName(data,key)} 已移除</label></div>`)}
      </div>
      ${data.nodes.filter(n=>n.configured).length>1 && html`<div class="actions form-foot">
        ${button("observe-set","刷新候选节点","refresh","small","candidates")}
        <span class="micro">单次最多 3 台。刷新后请重新预览。</span></div>`}
    </fieldset>
    <p class="micro form-foot">预览会扣除本控制端的 CPU、内存和显卡预留。多卡按每卡预算分别核对。提交后锁定原节点与 Attempt，断网不会自动换机。</p>
  </section>
  <section class="form-block">
    ${heading("04","输出策略","每行一个文件名")}
    <div class="fields">
      <label>允许取回的文本结果<textarea name="outputs" rows="2" class="mono"
        placeholder="metrics.json">${s.outputs.join("\n")}</textarea></label>
      <label>检查点文件名<textarea name="checkpoints" rows="2" class="mono"
        placeholder="best.pt">${s.checkpoints.join("\n")}</textarea></label>
    </div>
    <div class="fields">
      ${amount("每路日志上限","log_bytes",s.log_bytes/1024,1/1024,limits.log_mib*1024,"KiB",1/1024)}
      ${amount("结果合计上限","artifact_bytes",s.artifact_bytes/1024,1/1024,limits.artifact_mib*1024,"KiB",1/1024)}
    </div>
    <p class="micro form-foot">写入 LABMOOR_OUTPUT_DIR。两类各最多 8 个文件，检查点用 .pt、.pth、.ckpt 或 .safetensors。
      默认只建索引，封存后可单独批准分段取回。</p>
  </section>`;
}

/** @param {Candidate} c */
function capacity(c) {
  const stale=c.blocked.includes("SURVEY_STALE");
  const remaining=stale && c.available.cpu==null && c.available.memory_mib==null?
    "CPU 和内存余量待核对":"剩余 "+(c.available.cpu ?? "—")+" 核 · "+mib(c.available.memory_mib);
  return html`<div class="micro">${remaining}${stale?" · 计划记录 "+c.held+" 项预留":
    c.held?" · "+c.held+" 项预留":""}</div>
    ${stale && html`<div class="micro">预留和余量按本计划估算，可能漏计同机其他入口。
      ${link("nodes/"+c.host,"核对节点","right","text-link small")}，另行批准刷新环境和存储后再预览。</div>`}`;
}

/** @param {Dashboard} data @param {Candidate[]} rows */
export function choices(data,rows) {
  return html`<ul class="candidates">${rows.map(c=>html`<li>
    <div class="spread"><strong>${nodeName(data,c.host)}</strong>${status(c.status)}</div>
    ${capacity(c)}
    ${c.budget && html`<div class="micro">拟声明 ${budgetBytes(c.budget.requested,c.budget.remaining)} ·
      剩余额度 ${budgetBytes(c.budget.remaining,c.budget.requested)}${c.budget.shortfall ? " · 还差 "+budgetBytes(c.budget.shortfall) : ""}</div>`}
    ${c.devices.map(g=>html`<div class="candidate-device">
      <div class="spread micro"><code>${gpuName(g)}</code>
        <span>${g.selected?"目标卡 · ":""}${mib(g.free_mib)} 空闲</span></div>
      ${g.reserved_mib!=null && html`<div class="micro">本控制器预留 ${mib(g.reserved_mib)} · 初筛可用 ${mib(g.available_mib)}</div>`}
      ${g.issues.length>0 && html`<div class="micro card-issues">
        ${g.utilization!=null?"利用率 "+g.utilization+"% · ":""}${g.issues.map(explain).join("，")}</div>`}
    </div>`)}
    ${[...c.blocked,...c.waiting].filter(v=>!c.devices.some(g=>g.selected && g.issues.includes(v)))
      .map(v=>html`<span class="reason" title="${v}">${explain(v)}</span>`)}
    <div class="micro">观测于 ${time(c.observed_at)}</div>
  </li>`)}</ul>`;
}

/** @param {Dashboard} data @param {Plan|null} plan */
export function preview(data,plan) {
  if (!plan) return html`<div class="spread"><h3>放置预览</h3>${icon("nodes")}</div>
    <p>从本地读取快照，核对环境、资源与候选节点。生成计划不会发起 SSH 或运行代码。</p>
    <button type="submit" class="btn primary wide" form="experiment">${icon("search")}生成计划</button>
    ${button("save-draft","保存离线草稿","source","wide")}
    <p class="micro">仅在本机冻结勾选的源码和配置。草稿可以重开、保存为模板或生成变体，不会自动提交。</p>
    <ol class="review-steps"><li>核对入口、文件与参数</li><li>查看节点排序与阻塞原因</li>
      <li>确认放置后单次提交</li></ol>`;
  const aged=plan.ready && !plan.can_launch;
  return html`<div class="spread"><h3>${plan.local_source?"离线草稿已保存":"放置预览"}</h3>
    ${plan.local_source?status("DRAFT","仅本机"):status(plan.review_error?"RECHECK":aged?"STALE":plan.ready?"READY":plan.choices[0].status)}</div>
    <dl class="facts stacked">
      ${plan.placement && pairRow(aged?"原预览放置":plan.ready?"选中放置":"等待目标",placement(data,plan.placement))}
      ${pairRow("快照",hash(plan.snapshot))}
      ${plan.bytes!=null && pairRow("源码",bytes(plan.bytes))}
      ${plan.environment && pairRow("环境",hash(plan.environment))}
      ${ancestry(plan.baseline,plan.variant)}
      ${plan.local_source?pairRow("保存时间",time(plan.created,true)):
        !plan.review_error && pairRow(plan.ready?"核对截止":"计划失效",time(plan.ready?plan.review_until:plan.expires,true))}
    </dl>
    ${plan.local_source?note("已冻结本次选择的文件。请恢复原连接、刷新观测再重新评估。生成新计划后仍需批准。"):
      plan.review_error?note(explain(plan.review_error),"warn"):
      aged?note("放置依据已过期。请刷新候选节点，再重新预览。","warn"):choices(data,plan.choices)}
    ${!plan.ready && !plan.local_source && note("没有就绪的放置。请查看上面的原因，调整配置或刷新观测后重新预览。","warn")}
    ${plan.local_source?link("runs/drafts","查看本机草稿","list","btn wide"):
      button("launch","核对并提交","run","primary wide",plan.id,!plan.can_launch)}
    ${plan.matrix && link("matrix/"+plan.matrix.id,"查看矩阵 · "+plan.matrix.index+" / "+plan.matrix.count,"list","btn wide")}
    ${plan.local_source && plan.settings && link("matrix/from-"+plan.id,"参数矩阵 · seed / fold","plus","btn wide")}
    <button type="submit" class="btn wide" form="experiment">${icon("refresh")}重新预览</button>
    <div class="preview-actions">
      ${button("plan-files","核对文件","list","small",plan.id,!plan.settings || plan.bytes==null,
        plan.bytes==null?"旧记录缺少逐文件清单":"查看计划内的文件、大小与摘要")}
      ${button("save-template","保存模板","source","small",plan.id,!plan.settings)}
      ${button("variants","参数变体","settings","small",plan.id,!plan.settings?.argv.length,
        plan.settings?.argv.length?"替换单个参数并预览":"先添加一个启动参数")}
    </div>`;
}

/** @param {Dashboard} data @param {Settings} settings @param {Plan|null} plan
 * @param {SourceSelection|null} base */
export function compose(data,settings,plan,base) {
  if (!data.projects.length) return html`<div class="panel">${empty("先登记本地项目",
    "仅允许选择在控制端明确登记的项目文件。","source")}${button("help","登记步骤","help","center","project")}</div>`;
  const paused=data.nodes.filter(n=>n.error==="IDENTITY_UNVERIFIED");
  return html`${shortcuts(data)}
    ${paused.length>0 && html`<div class="note warn paused-inputs" role="region" aria-label="暂停的节点">
      ${icon("warning")}<div><strong>${paused.length} 台节点的身份待核实</strong>
      <p>已保留表单中的原选择。暂停节点的环境、输入和显卡暂时无法核实。
        可用本机登记保存离线草稿。生成可执行计划前请核实原连接，或单独选择可用节点。</p>
      <div class="actions">${paused.map(n=>link("nodes/"+n.key,"核对 "+nodeName(data,n.key),"nodes","text-link small"))}</div>
      </div></div>`}
    <div class="compose-layout"><form id="experiment" class="panel" autocomplete="off">
      <div class="compose-jump" role="group" aria-label="实验配置步骤">
        <div>${[["project","源码"],["environment","环境"],["gpu_count","资源"],["outputs","输出"]].map(
          ([key,label],i)=>button("field",String(i+1)+" "+label,"","small subtle",key))}</div>
        ${button("inspect-form","核对配置","shield","small")}
      </div>
      <section id="input-check" tabindex="-1" aria-label="本机配置核对" hidden></section>
      ${inputs(data,settings,base)}${resources(data,settings)}
      <footer class="form-actions">${button("clear-form","清空配置","","subtle")}
      ${button("save-draft","保存离线草稿","source")}
      <button type="submit" class="btn primary">${icon("search")}生成计划</button></footer>
    </form>
    <aside id="preview" class="panel pad preview" aria-live="polite">${preview(data,plan)}</aside></div>`;
}

/** @param {HTMLFormElement} form */
export function referenceSelection(form) {
  const count=form.querySelector("#reference-count");
  const empty=form.querySelector("#no-reference-match");
  if (!(count instanceof HTMLElement) || !(empty instanceof HTMLElement)) return;
  const field=form.querySelector("#reference-filter");
  const query=field instanceof HTMLInputElement?field.value.trim().toLowerCase():"";
  const only=form.querySelector("#reference-selected:checked")!==null;
  const items=form.querySelectorAll('select[name^="resource."]');
  let active=0,visible=0,hidden=0;
  for (const item of items) {
    if (!(item instanceof HTMLSelectElement)) continue;
    const selected=item.value!=="";
    const show=(!only || selected) && item.name.slice(9).toLowerCase().includes(query);
    if (selected) active++;
    if (show) visible++;
    else if (selected) hidden++;
    const row=item.closest("label");
    if (row) row.hidden=!show;
  }
  const limit=Number(count.dataset.limit);
  count.textContent=`已选 ${active} / ${limit} · 显示 ${visible} / ${items.length}`+
    (hidden?` · 另有 ${hidden} 个已选项未显示`:"")+(active>limit?` · 请减少 ${active-limit} 项`:"");
  count.classList.toggle("danger-text",active>limit);
  empty.hidden=visible>0;
}

/** Only the checked files belong to the draft. Filtering is a view change.
 * @param {HTMLFormElement} form @param {boolean} [choose] */
export function fileSelection(form,choose) {
  const entries=[...form.querySelectorAll('input[name="files"]')].filter(e=>e instanceof HTMLInputElement);
  const field=form.querySelector("#file-filter");
  const text=field instanceof HTMLInputElement?field.value.trim().toLowerCase():"";
  let match=0, changed=false,add=0,remove=0;
  for (const entry of entries) {
    const visible=entry.value.toLowerCase().includes(text);
    const label=entry.closest("label");
    if (label) label.hidden=!visible;
    if (!visible) continue;
    match++;
    if (entry.disabled) continue;
    if (choose!==undefined && entry.checked!==choose && (!choose || !entry.hasAttribute("data-missing"))) {
      entry.checked=choose;
      changed=true;
    }
    if (entry.checked) remove++;
    else if (!entry.hasAttribute("data-missing")) add++;
  }
  const chosen=entries.filter(e=>e.checked);
  const count=form.querySelector("#file-count");
  if (count) count.textContent=`已选 ${chosen.length} / ${entries.length}`+(text?` · 匹配 ${match}`:"");
  const empty=form.querySelector("#no-file-match");
  if (empty instanceof HTMLElement) empty.hidden=match>0;
  const pick=form.querySelector('[data-action="pick-files"]');
  const clear=form.querySelector('[data-action="unpick-files"]');
  if (pick instanceof HTMLButtonElement) pick.disabled=!add;
  if (clear instanceof HTMLButtonElement) clear.disabled=!remove;
  const entry=form.elements.namedItem("entry");
  const hint=form.querySelector("#entry-hint");
  if (entry instanceof HTMLSelectElement && hint instanceof HTMLElement) {
    const error=!entries.some(e=>e.value.endsWith(".py"))?"项目中没有已登记的 Python 入口。" :
      entry.value && !chosen.some(e=>e.value===entry.value)?"入口文件未选中。请将它加入快照或更换入口。":"";
    entry.setCustomValidity(error);
    hint.hidden=!error;
    hint.textContent=error;
  }
  return changed;
}

/** @param {string} value */
function lines(value) {
  const rows=value ? value.replaceAll("\r","").split("\n") : [];
  if (rows.at(-1)==="") rows.pop();
  if (rows.some(x=>x.trim().length===0)) throw new LocalError("INVALID_ARGUMENTS");
  return rows;
}

/** @param {HTMLFormElement} form @param {boolean} [validate] @param {boolean} [offline] @returns {Settings} */
export function readForm(form,validate=false,offline=false) {
  const input=new FormData(form);
  if (validate && !offline && form.querySelector("[data-paused]:checked")) throw new LocalError("PAUSED_SELECTION");
  if (validate && !input.has("hosts")) throw new LocalError("NO_CANDIDATES");
  if (validate && [...form.querySelectorAll("[data-missing]:checked")].some(
    e=>e.matches("[name=files]") || e.closest(".resource-picks") || !e.closest("[hidden]"))) {
    throw new LocalError("MISSING_BINDING");
  }
  /** @param {string} k */
  const value=k=>String(input.get(k) || "");
  /** @type {Reference[]} */
  const references=[];
  for (const [k,v] of input) {
    if (k.startsWith("resource.") && (v==="dataset" || v==="model")) {
      references.push({name:k.slice(9),kind:v});
    }
  }
  const gpu_count=Number(value("gpu_count"));
  const pins=Array.from({length:gpu_count},(_,i)=>value(pinName(i)));
  if (validate && gpu_count>=2 && pins.some(Boolean) && (!pins.every(Boolean) || new Set(pins).size!==gpu_count)) {
    throw new LocalError("PAIR_REQUIRED");
  }
  return {
    project:value("project"), group:value("group"),
    ...(value("description").trim()?{description:value("description").trim()}:{}),
    ...(value("dataset_label").trim()?{dataset_label:value("dataset_label").trim()}:{}),
    files:Array.from(form.querySelectorAll("input[name=files]:checked"),
      e=>/** @type {HTMLInputElement} */ (e).value),
    entry:value("entry"), argv:lines(value("argv")), hosts:input.getAll("hosts").map(String),
    preferred_host:value("preferred_host") || null,
    environment:value("environment") || null,
    imports:value("imports").split(",").map(v=>v.trim()).filter(Boolean),
    libraries:input.has("libraries"), references, gpu_count,
    gpu_uuid:gpu_count>=2 ? (pins.some(Boolean)?pins:null) : (gpu_count ? pins[0] || null : null),
    min_free_mib:gpu_count ? Number(value("min_free_mib")) : 0,
    cpu:Number(value("cpu")), memory_mib:Number(value("memory_mib")), seconds:Number(value("seconds")),
    log_bytes:Number(value("log_bytes"))*1024, artifact_bytes:Number(value("artifact_bytes"))*1024,
    outputs:lines(value("outputs")),checkpoints:lines(value("checkpoints"))
  };
}


/** @type {Record<string,string>} */
const fieldNames={
  description:"实验说明",dataset_label:"数据集标签",settings:"表单",group:"实验组",entry:"Python 入口",files:"快照文件",argv:"启动参数",
  outputs:"文本结果",checkpoints:"检查点",environment:"环境与远端输入",hosts:"候选节点",
  references:"数据与模型",cpu:"CPU 核数",memory_mib:"主机内存",seconds:"时限",
  log_bytes:"日志上限",artifact_bytes:"结果上限"
};

/** @type {Record<string,string>} */
const fieldHints={
  description:"请用一行简述研究目的，最多 240 字，不能含尖括号或斜杠。",
  dataset_label:"请用一行标识数据集，最多 96 字，不能含尖括号或斜杠。",
  group:"请使用英文字母或数字开头，仅含英文、数字、短横线和下划线。",
  entry:"入口必须是已勾选的 .py 文件。",
  argv:"每行一个可打印的字面参数，最多 64 行，每行不超过 512 个字符。",
  outputs:"最多 8 个不重复的文本文件名，支持 .txt、.json、.csv 和 .md。请勿填路径。",
  checkpoints:"请使用不重复的检查点文件名，不能带目录。支持 .pt、.pth、.ckpt 和 .safetensors。",
  environment:"请检查导入模块、环境与显卡设置是否兼容。",
  hosts:"优先节点也必须在所选的候选节点中。",
  references:"请选择登记的数据和模型，合计不能超过当前输入上限。"
};

/** @param {Dashboard} data @param {InputReview} review */
export function checkedInputs(data,review) {
  return html`<header class="spread">
      <h3>${review.valid?"本机输入核对通过":"请核对以下设置"}</h3>
      <span class="micro">已登记信息 · 未连接远端</span>
    </header>
    ${review.snapshot && html`<div class="inline">快照 ${hash(review.snapshot)}
      <span>${review.files} 个文件 · ${bytes(review.bytes)}</span></div>`}
    ${review.issues.map(issue=>{
      const generic=["INVALID_MESSAGE","INVALID_REQUEST","INVALID_PROFILE","TYPE_DENIED","INVALID_HOSTS",
        "INVALID_ENVIRONMENT","INVALID_DEVICE","PATH_COLLISION","INVALID_RESOURCES"].includes(issue.code);
      const hint=generic?fieldHints[issue.field] || "请检查内容、类型及当前登记范围。":explain(issue.code);
      return html`<div class="check-problem">${button("field",fieldNames[issue.field] || "配置","right","small",issue.field)}
        <span>${hint}</span></div>`;
    })}
    ${review.nodes.length>0 && html`<ul class="config-matches">${review.nodes.map(item=>html`<li>
      <b>${nodeName(data,item.node)}</b>
      <span class="${item.matches?"":"danger-text"}">${item.matches?"输入登记齐全":
        [!item.environment?"缺少环境":"",item.missing?"缺 "+item.missing+" 项数据或模型":""].filter(Boolean).join("、")}</span>
      <span class="micro">登记于 ${time(item.registered_at,true)}</span>
    </li>`)}</ul>`}
    <p class="micro">${review.valid?"保存草稿或生成计划时会再次核对本次输入。请另行检查硬件、部署和环境的当前状态。":
      "点击字段名可返回修改。尚未保存或创建计划。"}</p>`;
}

/** @param {HTMLFormElement} form @param {string} field */
export function goToField(form,field) {
  const elements=[...form.elements].filter(e=>e instanceof HTMLElement && !e.matches(":disabled"));
  const named=elements.find(e=>field==="references"?e.getAttribute("name")?.startsWith("resource."):
    e.getAttribute("name")===field);
  const target=named || (field==="files"?form.querySelector(".snapshot-select summary"):null)
    || form.elements.namedItem(field==="references"?"environment":"project");
  if (!(target instanceof HTMLElement)) return;
  const details=target.closest("details");
  if (details) details.open=true;
  const hidden=target.closest("[hidden]");
  const focus=hidden?form.querySelector(field==="references"?"#reference-filter":"#file-filter"):target;
  if (focus instanceof HTMLElement) {
    focus.focus({preventScroll:true});
    focus.scrollIntoView({block:"center"});
  }
}
