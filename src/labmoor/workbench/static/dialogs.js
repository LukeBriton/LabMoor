import {
  budgetBytes, bytes, byId, explain, hash, html, icon, link, mib, mount, nodeName, note,
  observationError, option, pairRow, placement, runtimeLimit, short, status, time
} from "./common.js";
import {ancestry} from "./templates.js";

const dialog=/** @type {HTMLDialogElement} */ (byId("dialog"));
const verbs={
  launch:"提交实验",observe:"刷新硬件",refresh:"刷新节点与环境",status:"核对原实验状态",
  "route-status":"从备用路线核对状态",
  sync:"增量同步",cancel:"请求取消",measure:"核算留存占用",follow:"跟踪训练日志",collect:"补齐所选文件",
  download:"分段取回文件"
};

/** @param {string} title @param {ReturnType<typeof html>} body @param {string} [positive]
 * @param {string} [style] @param {string} [acknowledge] @param {string} [expires]
 * @returns {Promise<boolean>} */
export function open(title,body,positive="",style="primary",acknowledge="",expires="") {
  if (dialog.open) return Promise.resolve(false);
  mount(dialog,html`<header class="dialog-title"><h2 id="dialog-title">${title}</h2>
    <button class="icon-btn" type="button" id="dialog-x" aria-label="关闭">${icon("close",20)}</button></header>
    <div class="dialog-body" tabindex="0" role="region" aria-labelledby="dialog-title">${body}</div>
    ${acknowledge && html`<label class="check acknowledge">
      <input type="checkbox" id="acknowledge">${acknowledge}</label>`}
    <footer class="dialog-actions">
      <button type="button" class="btn" id="dialog-close">${positive?"返回":"关闭"}</button>
      ${positive && html`<button class="btn ${style}" type="button" id="dialog-approve"
        ${acknowledge?"disabled":""}>${positive}</button>`}</footer>`);
  byId("dialog-x").onclick=()=>dialog.close("close");
  byId("dialog-close").onclick=()=>dialog.close("close");
  let timer=0;
  if (positive) {
    const accept=/** @type {HTMLButtonElement} */ (byId("dialog-approve"));
    const expired=()=>expires!=="" && Date.now()>=Date.parse(expires);
    const lock=()=>{
      accept.textContent="已过期，请返回核对";
      accept.disabled=true;
    };
    if (expires) timer=window.setTimeout(lock,Math.max(0,Date.parse(expires)-Date.now()));
    accept.onclick=()=>{
      if (expired()) { lock(); return; }
      for (const field of dialog.querySelectorAll("input,select,textarea")) {
        if ((field instanceof HTMLInputElement || field instanceof HTMLSelectElement ||
          field instanceof HTMLTextAreaElement) && !field.reportValidity()) return;
      }
      dialog.close("approve");
    };
    if (acknowledge) {
      const checkbox=/** @type {HTMLInputElement} */ (byId("acknowledge"));
      checkbox.onchange=()=>{ accept.disabled=!checkbox.checked || expired(); };
    }
  }
  dialog.returnValue="";
  dialog.showModal();
  return new Promise(resolve=>{
    dialog.addEventListener("close",()=>{
      clearTimeout(timer);
      resolve(dialog.returnValue==="approve");
    },{once:true});
  });
}

/** @param {Dashboard} data @param {Plan} plan @param {boolean} withdraw */
export function editDraft(data,plan,withdraw) {
  return open(withdraw?"移出未提交计划":"重新评估放置",html`
    <dl class="facts">
      ${pairRow("项目",plan.settings?.project || "受保护项目")}
      ${pairRow("原计划",hash(plan.id))}
      ${pairRow("原预览",time(plan.created,true))}
      ${pairRow("文件快照",hash(plan.snapshot))}
      ${plan.placement && pairRow("原候选",placement(data,plan.placement))}
    </dl>
    ${withdraw?note("移出后不能提交此计划。原台账仍保留，不会影响任何已提交实验。","warn"):
      note("核对原文件与配置，按最新本机观测生成一份新计划。成功后原计划关闭，提交需要另行确认。")}
    <p>仅更新本机台账，不连接研究节点。</p>`,
    withdraw?"确认移出":"重新评估",withdraw?"danger-solid":"primary");
}

/** @param {ImportReview} row */
function configChanges(row) {
  if (!row.changes) return "";
  /** @param {string} label @param {ConfigDelta} c */
  const counts=(label,c)=> c.added || c.removed || c.changed?
    pairRow(label,`新增 ${c.added} · 移除 ${c.removed} · 修改 ${c.changed}`):"";
  const rows=row.host===null?[
    row.changes.root?pairRow("项目根目录","已改变，请核对新目录"):"",
    counts("文件列表",row.changes.files)
  ]:[
    counts("环境配置",row.changes.environments),counts("资源引用",row.changes.resources),
    counts("目录清单",row.changes.catalog),counts("链接绑定",row.changes.aliases)
  ];
  return html`<h3>与当前关联的差异</h3>
    ${rows.some(Boolean)?html`<dl class="facts">${rows}</dl>`:
      html`<p>关联配置相同。文件内容与远端状态请另行核对。</p>`}`;
}

/** @param {Dashboard} data @param {ImportReview} row @param {boolean} save */
export function reviewRegistration(data,row,save) {
  const name=row.host===null?"项目 "+row.project:nodeName(data,row.host)+" 配置";
  return open(save?"核对本机配置":"撤回本机申请",html`
    <dl class="facts">${pairRow("目标",name)}
      ${pairRow("变更",row.replaces?"更新既有关联":"新增关联")}
      ${pairRow("有效至",time(row.expires,true))}
      ${row.host===null?[
        pairRow("本地源码",row.files+" 个文件 · "+bytes(row.bytes)),
        pairRow("快照",hash(row.snapshot))
      ]:[
        pairRow("环境",row.environments+" 个 · 其中 "+row.cooperative+" 个按协作模式使用"),
        pairRow("资源 / 目录清单 / 链接",row.resources+" / "+row.listings+" / "+row.aliases)
      ]}
    </dl>
    ${configChanges(row)}
    <p>CLI 审核指纹 · confirm</p><pre class="code-block confirm-digest">${row.confirm}</pre>
    ${note(save?"仅在核对私有 TOML 和完整指纹后保存。保存不会连接节点、修改环境或启动实验。":
        "撤回后原关联保持不变，私有配置文件仍然保留。",row.replaces && save?"warn":"")}
    `,save?"保存关联":"撤回申请",save?"primary":"",save?"我已核对本机配置及以上完整指纹":"",row.expires);
}

/** @param {SourceRef} source
 * @returns {Promise<{label: string; mode: SourceRef["mode"]}|null>} */
export async function recipeName(source) {
  const ok=await open("保存实验模板",html`<div class="dialog-fields">
    <label>模板名称<input id="recipe-label" required autofocus maxlength="48" autocomplete="off"
      placeholder="如 单卡验证"></label>
    <span class="micro">使用汉字、字母、数字、下划线、短横线或内部空格。请勿包含私有标识。</span>
    <label>下次预览使用<select id="recipe-mode">
      ${source.mode==="frozen" && option("frozen","冻结快照 · "+short(source.snapshot),"frozen")}
      ${option("current","当前项目源码",source.mode)}
    </select></label></div>
    ${note("仅保存本机计划引用。不会保留 SSH 授权、占用资源或提交实验。")}`,"保存到本机");
  if (!ok) return null;
  const label=/** @type {HTMLInputElement} */ (byId("recipe-label")).value;
  const mode=/** @type {HTMLSelectElement} */ (byId("recipe-mode")).value;
  return {label,mode:mode==="frozen"?"frozen":"current"};
}

/** @param {Plan} p */
export async function priorityDialog(p) {
  const selected=String(p.organization.priority);
  if (!await open("调整队列顺序",html`<div class="dialog-fields">
    <label>${p.settings?.group || short(p.id)} · 本机优先级
      <select id="manual-priority">${option("1","高",selected)}${option("0","普通",selected)}
        ${option("-1","低",selected)}</select></label>
    <p>活跃计划按优先级排序，同级最近创建的在前。只更改人工审阅顺序，资源预留和准入规则保持不变。</p>
  </div>`,"保存顺序")) return null;
  return Number(/** @type {HTMLSelectElement} */ (byId("manual-priority")).value);
}

/** @param {ResourceEntry} r */
export async function resourceDialog(r) {
  if (!await open("编辑资源标注",html`<div class="dialog-fields">
    <p>${r.name} · 仅保存到本机。请勿填写身份、路径、凭据或受限数据。</p>
    ${r.category==="directory" && html`<label>目录用途<select id="asset-role">
      ${option("directory","待分类目录",r.role)}${option("dataset","数据集",r.role)}
      ${option("model","模型",r.role)}</select></label>`}
    <label>版本标签 <span class="hint">最多 24 字，首字符用文字、数字或下划线</span>
      <input id="asset-version" maxlength="24" value="${r.version}" autocomplete="off" placeholder="例如 v2.1"></label>
    <label>本机备注 <span class="hint">单行，最多 320 字</span>
      <input id="asset-note" maxlength="320" value="${r.note}" autocomplete="off"></label>
    <label>身份比对基线<select id="asset-comparison">
      ${option("keep",r.baseline?"保留原基线":"暂不设置","keep")}
      ${r.fresh && r.identity && option("adopt","使用近期核验 · "+short(r.identity,12),"keep")}
      ${r.baseline && option("clear","移除比对基线","keep")}
    </select></label>
    <p class="micro">${r.fresh?"选择后，后续调查会与此身份比对。":"仅近期有效调查可设为新基线。"}
      仅影响本机显示，不会变更数据文件、安装环境或改变准入条件。</p>
  </div>`,"保存标注")) return null;
  /** @param {string} id */
  const value=id=>/** @type {HTMLInputElement|HTMLSelectElement} */(byId(id)).value.trim();
  return {role:r.category==="environment"?"environment":value("asset-role"),version:value("asset-version"),
    note:value("asset-note"),comparison:value("asset-comparison")};
}

/** @param {ResourceEntry} r */
export function useResourceDialog(r) {
  return open("预填新实验",html`<p>使用 ${r.name} 和所属节点打开新建实验。
    当前未保存的表单内容会被替换，已保存草稿保留。</p>`,"预填表单");
}

/** @param {Detail} d */
export async function organizeDialog(d) {
  const v=d.organization;
  if (!await open("整理实验",html`<div class="dialog-fields">
    <label>标签 <span class="hint">最多 8 个，以逗号分隔</span>
      <input id="run-tags" maxlength="208" value="${v.tags.join(", ")}" autocomplete="off"></label>
    <label>本机备注 <span class="hint">单行，最多 320 字</span>
      <input id="run-note" maxlength="320" value="${v.note}" autocomplete="off"></label>
    <label class="check"><input id="run-archived" type="checkbox" ${v.archived?"checked":""}
      ${d.held?"disabled":""}>本机归档，保留实验记录、结果和预留证据</label>
    <p class="micro">${d.held?"原实验仍在核对或执行，不能归档。":""}请勿填写路径、身份、原始数据或凭据。
      整理记录只在本机显示，不进入共享摘要或模型工具。</p>
  </div>`,"保存整理")) return null;
  /** @param {string} id */
  const field=id=>/** @type {HTMLInputElement} */(byId(id));
  return {tags:field("run-tags").value.split(/[,，]/).map(s=>s.trim()).filter(Boolean),
    note:field("run-note").value.trim(),archived:field("run-archived").checked};
}

/** @param {Detail} d */
export function retryDialog(d) {
  return open("从终态准备重试",html`<dl class="facts">
    ${pairRow("原 Run",hash(d.run))}${pairRow("原 Attempt",hash(d.attempt))}
    ${pairRow("已核实终态",status(d.execution))}${pairRow("冻结快照",hash(d.snapshot))}
    ${pairRow("原配置",d.group+" · "+(d.environment || "系统 Python"))}
    </dl>${note("将生成独立的本机草稿。新 Run 与 Attempt 使用新编号，继承冻结文件和配置。提交前需重新评估、检查当前绑定并重新批准。")}`,"准备新草稿");
}

/** @param {Plan} p */
export async function variantValues(p) {
  const argv=p.settings?.argv || [];
  if (!argv.length) return null;
  const ok=await open("预览参数变体",html`<div class="dialog-fields">
    <label>替换启动参数中的一项<select id="variation-slot" required>
      ${argv.map((v,i)=>option(String(i+1),(i+1)+" · "+JSON.stringify(v),String(argv.length)))}
    </select></label>
    <label>候选值 · 每行一项<textarea autofocus required class="mono" id="variation-values"
      rows="5" placeholder="0.001&#10;0.003&#10;0.005"></textarea></label>
    <span class="micro">2 至 6 个不同的值。保留行内空格，按字面传递，不拆分或执行。</span></div>
    ${note("每个变体都会生成独立预览。源码必须与原计划一致，提交时逐项核对和授权。")}`,"生成预览");
  if (!ok) return null;
  const position=Number(/** @type {HTMLSelectElement} */ (byId("variation-slot")).value);
  const lines=/** @type {HTMLTextAreaElement} */ (byId("variation-values")).value;
  return {position,values:lines.replace(/\n$/,"").split("\n")};
}

/** @param {SnapshotReview|WorkingReview} value */
function manifest(value) {
  const {current,baseline,changes,files}=value;
  const live="working" in value?value.working:null;
  const git=live?.git;
  const terms={added:"新增",removed:"移除",modified:"修改",unchanged:"未变"};
  /** @param {SnapshotReview["files"]} items */
  const list=items=>html`<ul class="manifest-list" tabindex="0" aria-label="文件大小及 SHA-256">
    ${items.map(f=>html`<li>
      <div class="file-line"><code>${f.path}</code>
        ${f.change && html`<span class="file-flag ${f.change}">${terms[f.change]}</span>`}</div>
      ${f.git && html`<div class="file-line micro">
        <span>${f.git.matches_index===null?"未跟踪":f.git.matches_index?"与索引相同":"与索引不同"}</span>
        ${f.git.staged && html`<span>已暂存${terms[f.git.staged]}</span>`}</div>`}
      ${f.before && f.change!=="unchanged" && html`<div class="file-line micro">
        <span>对照 · ${bytes(f.before.bytes)}</span>${hash(f.before.sha256,16)}</div>`}
      ${f.after && html`<div class="file-line micro">
        <span>本次 · ${bytes(f.after.bytes)}</span>${hash(f.after.sha256,16)}</div>`}
    </li>`)}
  </ul>`;
  const focus=files.filter(f=>f.change!=="unchanged");
  const rest=files.filter(f=>f.change==="unchanged");
  return html`<section class="source-review" aria-label="快照清单">
    <div class="spread"><h3>${current.count} 个文件 · ${bytes(current.bytes)}</h3>${hash(current.snapshot)}</div>
    ${live && html`<div class="spread micro"><span>${live.project} · 工作文件来源</span>${hash(live.origin)}</div>
      ${git?html`<div class="spread micro"><span>Git · HEAD</span>${git.head?hash(git.head):"尚无提交"}</div>
        <p class="micro">已暂存 ${git.staged} · 工作文件与索引不同 ${git.changed} · 未跟踪 ${git.untracked}</p>
        <p class="micro">只比较所选文件内容。换行和 Git 过滤器可能造成字节差异。</p>`
        :html`<p class="micro">登记根目录没有 Git 仓库信息。</p>`}
      ${live.against && html`<div class="spread micro"><span>最近实验</span>${hash(live.against)}</div>`}`}
    ${baseline && html`<div class="spread micro"><span>对照快照 · ${bytes(baseline.bytes)}</span>${hash(baseline.snapshot)}</div>`}
    ${changes && html`<p class="file-changes">新增 ${changes.added} · 修改 ${changes.modified} · 移除 ${changes.removed} · 未变 ${changes.unchanged}</p>`}
    ${baseline && !changes && note("对照只有快照摘要，无法逐项计算变更。","warn")}
    ${focus.length>0 && list(focus)}
    ${rest.length>0 && html`<details ${focus.length?"":"open"}>
      <summary>${rest.length} 个文件内容未变</summary>${list(rest)}</details>`}
    <p class="micro">${live?"按当前工作文件计算 SHA-256。移除表示未纳入本次选择。尚未冻结或提交。":"按记录的相对路径核对大小和 SHA-256。点击可复制完整摘要。未重读当前工作目录或远端文件。"}</p>
  </section>`;
}

/** @param {SnapshotReview|WorkingReview} value */
export function snapshotDialog(value) {
  return open("working" in value?"核对本机工作文件":"核对快照文件",manifest(value));
}

/** @param {Dashboard} data @param {Review} review */
export function authorize(data,review) {
  const op=review.operation;
  const title=verbs[op];
  const plan=review.plan;
  const settings=plan?.settings;
  const body=html`<div class="review-head">${icon("shield",21)}
    <div><strong>${nodeName(data,review.host)} · 单次授权</strong>
    <span>有效至 ${time(review.expires,true)}，仅限以下操作</span></div></div>
    <dl class="facts">
      ${review.route && [
        pairRow("路线",hash(review.route.key,16)),
        pairRow("声明网络",review.route.network),
        pairRow("原绑定",hash(review.route.primary,16)),
        pairRow("本次绑定",hash(review.route.alternate,16)),
        pairRow("原部署",hash(review.route.deployment,16)),
        pairRow("SSH 连接","最多两次，先核对原 Runner，再读取状态")
      ]}
      ${review.agent && [
        pairRow("来源","Agent 共享 "+short(review.agent.share,8)+" · 请求 "+review.agent.number),
        pairRow("SSH 连接","只连接原节点，至多两次，含一次握手")
      ]}
      ${review.agent_read && pairRow("读取范围","从 "+review.agent_read.offset+" B 起，最多 "+bytes(review.agent_read.bytes))}
      ${pairRow("操作",review.actions.join(" · "))}
      ${review.run && pairRow("原始 Run",hash(review.run,16))}
      ${review.attempt && pairRow("原始 Attempt",hash(review.attempt,16))}
      ${review.names.length>0 && pairRow("选中内容",review.names.join(" · "))}
      ${review.download && review.window && [
        pairRow("文件大小",budgetBytes(review.download.size)+" · 已核验 "+budgetBytes(review.download.offset)),
        pairRow("本次最多",budgetBytes(review.window.bytes??0)+" · 每段不超过 "+budgetBytes(review.window.chunk)),
        pairRow("SSH 连接",review.window.seconds+" 秒内最多 "+review.window.rounds+" 次"),
        pairRow("文件身份",hash(review.download.identity)),
        pairRow("来源",review.download.pinned?"续传时核对首次读取的文件属性":"首次读取时固定文件属性"),
        pairRow("封存摘要",review.download.sha256?hash(review.download.sha256):"原回执未记录内容摘要"),
        pairRow("部署证明",hash(review.download.proof)),
        pairRow("读取协议",review.download.protocol+" · 仅限此文件"),
        pairRow("本机目标","私有控制根 / research / downloads / "+short(review.download.key,12)),
      ]}
      ${review.window && !review.download && [
        pairRow("连续读取",review.window.seconds+" 秒内最多 "+review.window.rounds+" 轮"),
        pairRow("每轮上限","每项 "+bytes(review.window.chunk)+" · 合计 "+bytes(review.names.length*review.window.chunk)),
        pairRow("SSH 连接","最多 "+(review.window.rounds+1)+" 次，含首次握手"),
        review.window.interval>0 && pairRow("最短间隔",review.window.interval+" 秒")
      ]}
      ${op==="measure" && [pairRow("Runner SHA-256",hash(review.runner)),pairRow("已结束的实验",String(review.attempts))]}
      ${op==="refresh" && [
        pairRow("已有环境",review.environments?.join("、") || "无"),
        pairRow("远端引用",review.resources?.join("、") || "无"),
        pairRow("目录元数据",String(review.listings || 0)+" 项")
      ]}
      ${settings && plan && [
        pairRow("项目 / 入口",settings.project+" / "+settings.entry),
        pairRow("实验组",settings.group),
        settings.description && pairRow("实验说明",settings.description),
        settings.dataset_label && pairRow("数据集标签",settings.dataset_label),
        pairRow("放置",plan.placement && placement(data,plan.placement)),
        pairRow("申请资源",settings.cpu+" 核 · "+mib(settings.memory_mib)+" · "+runtimeLimit(settings.seconds)),
        settings.gpu_count>0 && pairRow(settings.gpu_count>=2?"每卡显存预算":"显存预算",mib(settings.min_free_mib)),
        review.gpu_admissions?.map((card,i)=>pairRow("cuda:"+i+" · 尾号 "+card.suffix,
          "启动时利用率 ≤ "+card.max_utilization+"%"+(card.shared?" · 已预留 "+mib(card.shared.reserved_mib)+" / "+mib(card.shared.capacity_mib):""))),
        review.gpu_admission?.shared && pairRow("本控制器已预留",mib(review.gpu_admission.shared.reserved_mib)+" / "+mib(review.gpu_admission.shared.capacity_mib)),
        pairRow("环境",settings.environment || "系统 Python"),
        pairRow("启动导入",settings.imports.join("、") || "无"),
        pairRow("前缀动态库",settings.libraries?"启用":"未启用"),
        pairRow("环境指纹",hash(plan.environment)),
        pairRow("远端输入",settings.references.map(r=>(r.kind==="dataset"?"数据 ":"模型 ")+r.name).join("、") || "无"),
        pairRow("允许取回",["stdout","stderr",...settings.outputs].join("、")),
        pairRow("远端索引",settings.checkpoints.join("、") || "无"),
        pairRow("声明存储",bytes(plan.cost)),
        pairRow("快照",hash(plan.snapshot)), pairRow("计划",hash(plan.confirm)),
        ancestry(plan.baseline,plan.variant),
        pairRow("Run",hash(plan.run)),pairRow("Attempt",hash(plan.attempt))
      ]}
      ${pairRow("确认范围",hash(review.scope))}
    </dl>
    ${settings && html`<h3>启动参数 · argv</h3>
      <pre class="code-block">${JSON.stringify(settings.argv,null,2)}</pre>
      ${review.manifest && manifest(review.manifest)}
      ${settings.seconds===0 && note("本次运行不限时。关闭工作台或提交许可到期都不会停止已启动的任务。","warn")}
      ${review.gpu_admissions && note("请确认入口代码支持单进程多卡训练。显存和算力可能被其他任务占用。","warn")}
      ${review.gpu_admission && note((review.gpu_admission.shared?"将与本控制器的其他任务共用显卡。":"允许与其他进程共用显卡。")+
        "启动时利用率上限为 "+review.gpu_admission.max_utilization+"%。其他进程可能继续申请显存，超出预算仍可能耗尽显存。","warn")}
      ${((review.gpu_admission?.max_utilization || 0)>80 || review.gpu_admissions?.some(c=>c.max_utilization>80)) &&
        note("允许高负载共享。即使显存有富余，仍可能拖慢其他任务。启动前将再次核对每张卡的可用显存。","warn")}
      ${note("仅运行可信的单进程代码。资源和数据只读约定依赖协作，无法隔离同一用户下的其他进程。"+
        (plan?.cooperative?" 本次环境使用单独批准的协作信任。":""),"warn")}`}
    ${op==="cancel" && note("将向已核验的直接子进程请求终止。未完成的训练进度可能丢失。只有确认退出后才会解除资源预留。","warn")}
    ${op==="sync" && note("仅向原 Attempt 请求所选文件的下一个片段。每项最多 512 KiB，终态封存后才能验证完整内容。")}
    ${op==="collect" && note("从原节点按文本进度读取。已有的区间副本保留，不代替本次读取。")}
    ${review.window && note("仅从原 Attempt 续读。停止、离开实验、隐藏页面或连接中断时不再请求下一轮。已发出的读取可能完成，已校验的片段会保留。")}
    ${review.download && note("分段证据与最终副本存放在本机，需预留约两倍文件空间。旧检查点缺少封存摘要，无法排除首次下载前发生过的同大小修改。取回后请保持私有，不要直接加载不可信模型。","warn")}
    ${op==="status" && note("只核对原节点留存的执行证据，不会重新提交。")}
    ${review.route && note("核实站点授权和独立信任后再连接。只核对原 Attempt，不切换默认路线，不重投实验。","warn")}
    ${op==="measure" && note("核对当前部署的归档和终态回执，以受管目录留存更新这批作业的存储预算占用，可能增加或减少余额。不删除文件，不读取日志、数据集或检查点内容。")}
    ${(op==="refresh" || op==="observe") && note("通过已绑定的 SSH 连接执行只读观测。不会安装软件、启动项目或修改环境。")}
  `;
  return open(title,body,"确认"+title,op==="cancel"?"danger-solid":"primary",
    review.route?"我已核对站点许可、主机信任和路线绑定，同意本次只读连接":
    review.agent?"我已独立核对原实验、请求动作和范围，同意本次连接":
    op==="download"?"我有权取回这个文件，已核对来源、大小和本机保存位置":
    op==="cancel"?"已核对原始 Attempt 和停止影响":op==="launch"?"已核对来源、参数、输入、放置、资源和输出策略":"",
    review.expires);
}

/** @param {ObjectLocal} item */
export function localDownload(item) {
  return open(item.verified?"本机副本已核验":"已核对本机分段",html`
    <dl class="facts">${pairRow("已核验",bytes(item.bytes))}
      ${item.sha256 && pairRow("完整 SHA-256",hash(item.sha256))}
      ${pairRow("原始 Run",hash(item.run))}
      ${item.verified && pairRow("生成端摘要",item.metrics_matched?
        "与同一实验的 metrics.json 一致":"未比对指标声明")}
    </dl>
    ${item.location?html`<p>文件位于私有控制根内，请按相对路径查找。</p>
      <pre class="code-block">${item.location}</pre>
      ${note("保留为二进制文件。请在确认内容来源与安全性后再使用。","warn")}`:
      note("还没有完整的本机副本。继续取回需要重新批准。")}
    ${note("本次检查未连接远端。")}`);
}

/** @param {Dashboard} data @param {Detail} d @param {Output} file */
export function reviewLocation(data,d,file) {
  return open("定位远端检查点",html`<p>依据该实验的封存回执，在本机保存原节点、部署、输出目录和文件清单。</p>
    <dl class="facts">
      ${pairRow("原节点",nodeName(data,d.placement.host))}
      ${pairRow("检查点",file.name)}
      ${pairRow("记录大小",file.bytes==null?"—":budgetBytes(file.bytes))}
      ${pairRow("文件身份",hash(file.identity))}
      ${pairRow("Run",hash(d.run))}
      ${pairRow("Attempt",hash(d.attempt))}
      ${pairRow("提交摘要",hash(d.submission))}
    </dl>
    ${note("只保存位置记录，不连接节点、不复制检查点。当前文件是否存在及其内容完整性仍待核实。")}`,
    "保存位置记录");
}

/** @param {string} record @param {string} digest */
export function savedLocation(record,digest) {
  return open("已保存私有位置记录",html`<p>在本机控制根下打开以下文件。用其中的 output 目录和文件名核对原位置。</p>
    <pre class="code-block">${record}</pre>
    <dl class="facts">${pairRow("位置记录 SHA-256",hash(digest,16))}</dl>
    ${note("该摘要仅校验本机 JSON。文件包含私有节点和目录信息，请勿上传或分享。","warn")}`);
}

/** @param {string} topic @param {Detail|null} [d] */
export function help(topic="",d=null) {
  if (topic==="export" && d) {
    return open("已导出已核验的文件",html`<p>文件位于控制端私有根下</p>
      <pre class="code-block">research/results/${d.run}/${d.attempt}/</pre>
      ${note("原文可能包含私人信息。请在受信环境中查看，不要将输出加入代码仓库。","warn")}`);
  }
  return open("工作台使用指南",html`<div class="help">
    <p>工作台与 CLI 共用同一份私有库存和台账。将示例中的 PRIVATE_CONTROLLER 替换为原控制端根目录。</p>
    <details ${topic==="backup"?"open":""}><summary>升级前的本机记录备份</summary>
      <p>先记下「诊断与设置」里的版本和控制根指纹。试用候选版请另建空白控制根。
      如需在原根切换版本，先核对未决实验、资源预留和同步进度。</p>
      <pre class="code-block">labmoor --home PRIVATE_CONTROLLER research capabilities --controller --json</pre>
      <p>等待本机操作结束，在原终端关闭工作台。
      使用对应安装目录的 CLI 核对同一个指纹，确认没有未撤销的研究许可。</p>
      <pre class="code-block">labmoor --home PRIVATE_CONTROLLER research check-controller --json
labmoor --home PRIVATE_CONTROLLER research backup --json</pre>
      <p>核对预览里的实验数、文件数和大小。五分钟内用 confirm 值替换 STAMP，
      再用保存后返回的 key 替换 SHA256，独立核对。</p>
      <pre class="code-block">labmoor --home PRIVATE_CONTROLLER research backup --confirm STAMP --json
labmoor --home PRIVATE_CONTROLLER research backup-check --key SHA256 --json</pre>
      <p>记录含敏感信息，只保存在原私有根的 research/backups。它包含台账、冻结源码、
      研究登记与 Runner 归档，不含数据集或大对象。不要覆盖现用台账、复用旧许可或分享此包。
      升级时另选新的应用目录，继续指定原控制根，用 --expect-controller 核对原指纹。</p></details>
    <details><summary>修改已有配置</summary>
      <p>从原控制端生成新的私有 TOML，逐项核对后再登记。保留 labmoor_base，避免覆盖其他修改。</p>
      <pre class="code-block">labmoor --home PRIVATE_CONTROLLER research config-copy --host HOST_ID --json</pre>
      <p>也可将 --host HOST_ID 换成 --project PROJECT_ID 复制项目清单，或用 --run RUN_ID 复制实验设置。
      实验设置只供新计划使用。需要恢复时请打开原实验。</p></details>
    <details ${topic==="environment" || !topic?"open":""}><summary>关联节点与既有环境</summary>
      <p>按随包示例创建私有 TOML 文件，填写已核准的前缀、资源目录和必要的物理链接绑定。命令先返回本机预览摘要。</p>
      <pre class="code-block">labmoor --home PRIVATE_CONTROLLER research configure --host HOST_ID --file host.local.toml --stage</pre>
      <p>重新读取台账，在节点页核对 CLI 指纹并保存，然后按需刷新元数据。
        首次安装 Runner 需在本机 CLI 另行批准。</p></details>
    <details ${topic==="project"?"open":""}><summary>登记项目与文件</summary>
      <p>在原控制端选择受信任的本机项目。逐个指定文件，可增加 --tracked-python src 列出 Git 已跟踪的 Python 源码。非 Git 项目可用 --scan-python src 发现候选文件。</p>
      <pre class="code-block">labmoor --home PRIVATE_CONTROLLER research select --project trial --directory PRIVATE_LOCAL_PROJECT --file train.py --file config.yaml</pre>
      <p>按返回的相对位置，在控制端根下找到清单，先逐项核对。将 PRIVATE_LIST 换成该清单的完整路径。</p>
      <pre class="code-block">labmoor --home PRIVATE_CONTROLLER research register --file PRIVATE_LIST --stage</pre>
      <p>重新读取台账，在项目页核对 CLI 指纹并保存。新建实验时只能选择已登记的项目文件。</p></details>
    <details><summary>提交与恢复</summary>
      <p>先刷新候选节点。在新建实验页选择入口、参数和资源，生成计划。放置没有阻塞时，可核对并提交一次。只有新鲜、已验证且在运行的进程支持取消。</p>
      <p>使用总览的「本机自检」或详情的「配置与证据」核验已保存的快照、Runner 归档和结果片段。核验不会连接主机。</p>
      <p>关闭窗口不会终止远端实验。用原私有根重开工作台，从实验记录打开相同 Run，核对状态后同步两路日志和所需结果。不要把连接中断当作失败重新提交。</p></details>
    <details><summary>键盘与隐私</summary>
      <p>按 <kbd>g</kbd> 返回总览，<kbd>n</kbd> 新建实验，<kbd>/</kbd> 搜索实验，<kbd>Esc</kbd> 关闭对话框。
      本地读取不会发起 SSH。进度行按白名单展示，身份和路径信息保留在控制端。</p></details>
  </div>`);
}

/** @param {Dashboard|null} data @param {Verification} report */
export function verification(data,report) {
  const sums=report.totals;
  const uncertain=report.runs.filter(r=>r.reconcile);
  const ok=report.ok;
  return open("本机记录核验",html`<div class="review-head">
    ${icon(ok?"shield":"warning",21)}<div><strong>${ok?"未发现本机证据冲突":"有记录需要人工核对"}</strong>
    <span>${time(report.at,true)} · 未连接远端</span></div></div>
    <dl class="facts">
      ${pairRow(report.issues.length?"可读取记录":"检查范围",report.runs.length+" 次实验 · "+report.runners.length+" 份部署")}
      ${report.plans && [
        pairRow("计划交叉核对",report.plans.total+" 份 · "+report.plans.linked+" 份关联实验"),
        pairRow("其他计划",report.plans.closed+" 份关闭 · "+report.plans.open+" 份未关闭（含过期）")
      ]}
      ${pairRow("Runner 归档",hash(report.runner_sha256))}
      ${pairRow("本机日志和文本",bytes(sums.local_bytes)+" · "+sums.verified+" 项完整核验")}
      ${pairRow("部分取回",sums.partial+" 项日志或文本")}
      ${pairRow("可补齐",sums.remaining+" 项封存日志或文本")}
      ${pairRow("检查点索引",sums.checkpoints+" 项 · 远端封存记录")}
      ${pairRow("分段取回",report.downloads.verified+" 份已核验 · "+report.downloads.partial+" 份部分取回 · "+bytes(report.downloads.bytes))}
      ${pairRow("异常输出",sums.unavailable+" 项不可用 · "+sums.truncated+" 项截断")}
    </dl>
    ${!ok && note("请保留原件并核对下列差异。不要重新部署、覆盖文件或换机提交。","bad")}
    ${report.issues.map(item=>note(explain(item),"bad"))}
    ${report.runners.filter(r=>r.issues.length).map(r=>
      note((data && r.host?nodeName(data,r.host):"原部署")+" · "+r.issues.map(explain).join(" "),"bad"))}
    ${report.runs.filter(r=>r.issues.length).map(r=>
      note("Run "+short(r.run)+" · "+r.issues.map(explain).join(" "),"bad"))}
    ${uncertain.length>0 && note("需要单独核对原状态 · "+uncertain.map(r=>short(r.run)).join("、"),"warn")}
    ${report.runs.length>0 && html`<details><summary>逐项查看</summary>
      <dl class="facts">${report.runs.map(r=>pairRow(short(r.run),r.issues.length?"需核对":
        "日志和文本 · "+r.verified+" 项完整 · "+r.remaining+" 项可补齐 · "+bytes(r.local_bytes)))}</dl></details>`}
    <p class="micro verify-foot">核对原授权、事件、程序归档、冻结源码和本机结果片段。
      执行失败、文件尚未取回或有远端检查点都可能出现在完整记录中。当前运行状态需另行核对。</p>`);
}

/** @param {string} code @param {boolean} [afterApproval] */
export function failure(code,afterApproval=false) {
  return open(afterApproval?"操作结果需要核对":"无法完成操作",html`
    ${note(explain(code),"bad")}<p><code>${code}</code></p>
    ${afterApproval && html`<p>如已发送请求，请重新读取本机台账，通过原 Run 查看记录并核对状态。不要重复提交。</p>`}`);
}

/** @param {string} message */
export function notice(message) {
  const spot=byId("notice");
  spot.textContent=message;
  spot.classList.add("show");
  setTimeout(()=>{ if (spot.textContent===message) spot.classList.remove("show"); },3500);
}

/** @param {string} value */
export async function copy(value) {
  try {
    await navigator.clipboard.writeText(value);
    notice("已复制 "+short(value));
  } catch {
    if (dialog.open) return;
    await open("复制标识",html`<pre class="code-block">${value}</pre>`);
  }
}

/** @param {ReportReview} report */
export function reportDialog(report) {
  if (report.saved) {
    return open("实验报告已保存",html`<p>请在本机原控制端根目录中打开</p>
      <pre class="code-block report-path">${report.directory}</pre>
      ${link("saved-report/"+report.sha256,"从已保存报告重新核验","chart")}
      <dl class="facts">
        ${pairRow("report.json",hash(report.sha256))}
        ${pairRow("measurements.csv",hash(report.csv_sha256))}
      </dl>
      ${note("报告含私有研究结果和实验编号，请独立复核后再考虑分享。","warn")}`,
      report.rows?"预览 TensorBoard 曲线":"");
  }
  return open("核对本机报告",html`<p>保存 JSON 证据摘要与 CSV 指标表。共 ${report.rows} 行数据，${bytes(report.bytes)}。</p>
    <dl class="facts">
      ${report.experiments.map((e,i)=>html`
        ${pairRow((i+1)+" · "+short(e.run),e.execution)}
        ${pairRow("指标来源",e.source?hash(e.source):"无核验指标，仅收录实验记录")}
        ${e.limited && note("此来源只保留最近 1,024 个历史样本。","warn")}
        ${e.warnings.map(w=>note(explain(w),"warn"))}`)}
    </dl>
    <p>报告含实验编号、状态、资源请求、来源指纹与已核验文件的指标。保留原始分值和冲突说明。
      不含命令行、文件名、远端路径、设备编号或原始日志。</p>
    ${note("仅保存到原控制端。不会同步文件、执行 SSH 或发送报告。")}
    <p>报告 SHA-256</p><pre class="code-block confirm-digest">${report.sha256}</pre>`,
    "保存到本机");
}

/** @param {EventExport} events */
export function eventDialog(events) {
  const saved=events.saved;
  return open(saved?"本机事件文件已保存":"TensorBoard 曲线预览",html`
    <p>${events.files} 份事件文件 · ${bytes(events.bytes)} · 仅含已核验的历史标量。</p>
    ${saved && html`<p>在原控制端根目录下，仅把以下子目录作为本机 TensorBoard 的日志目录。</p>
      <pre class="code-block event-path">${events.directory}</pre>`}
    <dl class="facts">
      ${events.experiments.map(e=>html`
        ${pairRow("实验 "+e.index,e.skipped?explain(e.skipped):
          e.events+" 步 · "+e.scalars+" 个标量 · 横轴 "+e.axis)}
        ${e.file && pairRow("文件摘要",hash(e.sha256))}
        ${e.limited && note("此来源只保留最近 1,024 个历史样本。","warn")}
        ${e.warnings.map(w=>note(explain(w),"warn"))}`)}
      ${pairRow("索引摘要",hash(events.index_sha256))}
    </dl>
    ${note("曲线使用原始步数和单精度数值。时间戳统一取终态时刻，不能用来估算每步时长。","warn")}
    <p>使用独立的本机 TensorBoard 查看。LabMoor 不启动其他服务，不读取远端事件流。</p>`,
    !saved && events.files?"保存事件文件":"");
}

/** @param {Dashboard} data @param {string[]|null} candidates @returns {Promise<NodeSelection|null>} */
export async function selectNodes(data,candidates) {
  const selected=candidates===null?[]:candidates;
  const scope=candidates===null?"observe":"refresh";
  const pending=open("选择要刷新的节点",html`
    <label>只读范围<select id="scope-select">
      ${option("observe","硬件 · CPU、内存和显卡",scope)}
      ${option("refresh","硬件及已关联的环境与目录元数据",scope)}
    </select></label>
    <fieldset><legend>选择 1 至 3 台已配置节点</legend>
      <div class="host-picks">${data.nodes.map(n=>html`<div>
        <label class="check"><input type="checkbox" name="inspect-node" value="${n.key}"
          ${n.configured && selected.includes(n.key)?"checked":""} ${n.configured?"":"disabled"}>
          ${nodeName(data,n.key)}</label>
        ${n.configured?status(n.state):"未配置或不可用"}
        <span>${n.observed_at?time(n.observed_at):"尚未观测"}</span>
      </div>`)}</div>
    </fieldset>
    <p aria-live="polite" class="micro" id="node-count"></p>
    <p>下一步会逐台列出范围。当前不会连接远端，也不会改变实验候选列表。</p>`,
    "核对范围");
  const boxes=Array.from(dialog.querySelectorAll('input[name="inspect-node"]'),
    b=>/** @type {HTMLInputElement} */ (b));
  const checked=()=>boxes.filter(b=>!b.disabled && b.checked).map(b=>b.value);
  const count=()=>{
    const n=checked().length;
    byId("node-count").textContent="已选 "+n+" 台"+(n>3?"，请减少到 3 台以内":"");
    /** @type {HTMLButtonElement} */ (byId("dialog-approve")).disabled=n<1 || n>3;
  };
  for (const box of boxes) box.onchange=count;
  count();
  if (!await pending) return null;
  const operation=/** @type {HTMLSelectElement} */ (byId("scope-select")).value;
  return {operation:operation==="refresh"?"refresh":"observe",hosts:checked()};
}

/** @param {Dashboard} data @param {NodeReview} review */
export function reviewNodes(data,review) {
  const environments=review.operation==="refresh";
  const count=review.rows.length;
  return open("核对多节点观测",html`<div class="review-head">${icon("shield",21)}
    <div><strong>${verbs[review.operation]} · ${count} 台</strong>
      <span>有效至 ${time(review.expires,true)}，最多 ${count*(environments?2:1)} 次 SSH</span></div></div>
    ${review.rows.map(r=>html`<dl class="facts">
      ${pairRow(nodeName(data,r.host),r.actions.join(" · "))}
      ${environments && [
        pairRow("已有环境",r.environments?.join("、") || "无"),
        pairRow("远端引用",r.resources?.join("、") || "无"),
        pairRow("目录元数据",String(r.listings || 0)+" 项")
      ]}
      ${pairRow("范围摘要",hash(r.scope))}
    </dl>`)}
    ${note("确认后按此顺序逐台连接。失败不重试，其他节点可独立完成。关闭页面不会撤回已确认的观测。不会安装软件或提交任务。")}`,
    "确认只读刷新","primary","",review.expires);
}

/** @param {Dashboard} data @param {NodeResults} result */
export function observedNodes(data,result) {
  const completed=result.rows.filter(r=>!r.error).length;
  return open("多节点观测结果",html`
    <h3>${completed} / ${result.rows.length} 台完成读取</h3>
    <dl class="facts">${result.rows.map(row=>{
      const n=data.nodes.find(n=>n.key===row.host);
      return pairRow(nodeName(data,row.host),row.error?
        html`<span class="danger-text">${observationError(row.error)}</span><br><code>${row.error}</code>`:
        html`${n?status(n.state):"请核对当前库存"} ${n?.observed_at?time(n.observed_at,true):""}
          ${n?.gpu_error && html`<br>GPU · ${explain(n.gpu_error)}`}`);
    })}</dl>
    ${note("完成读取仅表示收到了观测。请在节点页核对环境、存储和显卡状态，重新预览后再决定是否提交。")}`);
}


/** @param {StudyCard} card */
export function closeStudy(card) {
  return open("撤销试验授权？",html`<p>${card.axis} · ${card.metric} · ${time(card.created,true)}</p>
    <p>关闭此组后续试验和指标访问权限。已开始的操作可能完成。请在原实验中核对运行状态。</p>`,
    "确认撤销","danger-solid");
}

/** @param {string} share @param {number} number */
export function closeSharing(share,number) {
  const revoke=!number;
  return open(revoke?"撤销这份共享？":"拒绝这次请求？",html`
    <p>共享 <code>${short(share,8)}</code> ${number?"· 请求 "+number:""}</p>
    <p>${revoke?"后续模型调用和待审请求将被拦截。撤销无法收回已披露的信息，也不会停止已批准的操作或清除本机草稿。":
      "这条请求会永久关闭。不会连接研究节点，其余请求不受影响。"}</p>`,
    revoke?"确认撤销":"确认拒绝","danger-solid");
}


/** @param {HTMLTextAreaElement} source */
export async function editArguments(source) {
  const rows=source.value?source.value.split("\n"):[];
  if (rows.at(-1)==="") rows.pop();
  if (rows.length>64) {
    await open("启动参数超过上限",html`<p>请在原文本框中缩减到最多 64 个参数。</p>`);
    return;
  }
  const accepted=open("逐项编辑启动参数",html`<div class="argument-dialog">
    <p>编号对应传入程序的 argv 位置。每行保留空格和引号，不做命令解析。</p>
    <div id="arg-list"></div>
    <div class="spread"><button class="btn small" id="arg-add" type="button">添加参数</button>
      <span class="micro" role="status" id="arg-count"></span></div>
    <p class="micro">单项最多 512 个字符，不要填写凭据或私有路径。返回将放弃本轮编辑。</p>
    </div>`,"应用参数");
  const list=byId("arg-list");
  const add=/** @type {HTMLButtonElement} */(byId("arg-add"));
  const get=()=>[...list.querySelectorAll("input")].map(e=>e.value);
  /** @param {number} index */
  function focus(index) {
    const input=list.querySelectorAll("input")[index];
    if (input) input.focus();
    else add.focus();
  }
  /** @param {string[]} values */
  function show(values) {
    mount(list,html`${values.map((value,i)=>html`<div data-row="${i}">
      <label><span>${i+1}</span><input type="text" class="mono" aria-label="参数 ${i+1}" autocomplete="off"
        spellcheck="false" required value="${value}"></label>
      <div class="inline">
        <button type="button" class="btn small" data-shift="-1" aria-label="上移参数 ${i+1}"
          ${i?"":"disabled"}>↑</button>
        <button type="button" class="btn small" data-shift="1" aria-label="下移参数 ${i+1}"
          ${i+1<values.length?"":"disabled"}>↓</button>
        <button type="button" class="btn small subtle" data-shift="0"
          aria-label="移除参数 ${i+1}">移除</button>
      </div></div>`)}`);
    for (const field of list.querySelectorAll("input")) {
      const validate=()=>field.setCustomValidity(!field.value.trim()?"请填写参数或移除此项。":
        [...field.value].length>512?"请将参数缩短至 512 个字符以内。":"");
      field.oninput=validate;
      validate();
    }
    byId("arg-count").textContent=values.length+" / 64 项";
    add.disabled=values.length>=64;
    /** @type {HTMLButtonElement} */(byId("dialog-approve")).disabled=values.length>64;
  }
  show(rows);
  add.onclick=()=>{ const values=get(); show([...values,""]); focus(values.length); };
  list.onclick=e=>{
    if (!(e.target instanceof HTMLButtonElement)) return;
    const index=Number(e.target.closest("[data-row]")?.getAttribute("data-row"));
    const shift=Number(e.target.dataset.shift);
    const values=get(), other=index+shift;
    if (!shift) values.splice(index,1);
    else [values[index],values[other]]=[values[other],values[index]];
    show(values);
    focus(Math.min(other,values.length-1));
  };
  focus(0);
  if (await accepted && source.isConnected) {
    const literal=get().join("\n");
    if (source.value!==literal) {
      source.value=literal;
      source.dispatchEvent(new Event("input",{bubbles:true}));
    }
    source.focus();
  }
}
