/** Bounded projections of the same Run outputs, with reversible local-only intents. */
import {LocalError} from "./api.js";
import {budgetBytes,button,bytes,empty,explain,hash,html,icon,link,nodeName,note,option,pairRow,projectOptions,
  registrationTag,short,stamp,status,time,transferBytes} from "./common.js";
import {open} from "./dialogs.js";

const kinds={log:"日志",artifact:"结果",checkpoint:"检查点"};
const resultTabs={all:"全部文件",artifact:"结果文件",checkpoint:"检查点",log:"日志",verified:"已核验"};
const syncTabs={pending:"待取回",saved:"本机待办",next:"下一批",analysis:"待补分析文本",partial:"部分取回",
  issue:"异常与截断",verified:"已核验",all:"全部"};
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

const operations={RANGE:"已校验分段",SEALED:"待本机发布",PAUSED:"已暂停",LIMIT:"到达批准上限",EXPIRED:"批准已到期",
  FAILED:"取回中断",VERIFIED:"已发布副本"};

/** @param {Output} file */
export function needsText(file) {
  return file.kind==="artifact" && file.analysis?.verified===false && !!file.download &&
    (file.download.offset>0 || file.download.action==="VERIFIED");
}

/** @param {Output} file */
export function analysisProgress(file) {
  const a=file.analysis;
  if (!a) return file.kind==="checkpoint"?null:html`<span class="sub">分析进度不可用</span>`;
  return html`<div class="analysis-progress">
    <strong>分析文本 · ${a.verified?"已核验":"未核验"}</strong>
    <span>已读 ${budgetBytes(a.offset)}${!a.verified && (a.remaining===null?" · 余量未知":" · 余 "+budgetBytes(a.remaining))}</span>
    ${!a.verified && a.next_bytes!==null && html`<span>${a.next_bytes===0?"仍需一次空读取":"下次最多 "+budgetBytes(a.next_bytes)}</span>`}
    ${!a.verified && a.warning && html`<span class="danger-text">本次实验曾报告${a.warning==="GENERATION_CHANGED"?"来源":"内容"}变化，
      未必涉及此文件。请先核对原记录。</span>`}
  </div>`;
}

/** @param {Output} file */
export function objectButtons(file) {
  const activity=file.download;
  return html`
    ${file.can_download && button("download",activity?.offset?"续传":file.kind==="checkpoint"?"分段取回":"按区间取回",
      "down","small",file.key,false,"仅取回此文件，需单独批准")}
    ${file.can_finalize && button("download-finalize","本机核验发布","shield","small",file.key)}
    ${file.can_check && button("download-check",activity?.checksum?"核对副本":"核对分段","shield","small",file.key)}
    ${file.kind!=="log" && button("object-health","离线核对","search","small",file.key,false,
      "只查本机分段、副本与生成端声明，可能耗时较长")}
  `;
}

/** @param {Dashboard} data @param {SyncItem} item @param {boolean} sync @param {boolean} picking */
function row(data,item,sync,picking) {
  const [label,tone]=stages[item.state];
  const pane=item.kind==="log"?"logs":"outputs";
  const amount=item.bytes ?? item.available;
  const source=item.kind==="checkpoint";
  const key=item.key;
  const hint=item.recovery_error || item.last_error;
  const text=needsText(item);
  return html`<tr class="sync-row" data-kind="${item.kind}" data-key="${item.key}">
    <td data-name="文件">
      ${picking && item.can_collect && html`<label class="batch-pick">
        <input type="checkbox" name="task-file" value="${key}" aria-label="补齐 ${item.name}">批量选择
      </label>`}
      <a class="run-link" href="#detail/${item.run}/${pane}">
      <strong>${item.name}</strong><span class="sub">${kinds[item.kind]} · ${nodeName(data,item.host)}</span>
    </a></td>
    <td data-name="来源"><a class="text-link" href="#detail/${item.run}">${item.project}</a>
      ${registrationTag(data,item.project_scope)}
      <span class="sub">${item.group} · <code title="${item.run}">${short(item.run,8)}</code></span></td>
    <td data-name="状态"><span class="state ${tone}" title="${item.state}">${label}</span>
      ${item.truncated && html`<span class="sub danger-text">已截断</span>`}
      ${text && html`<span class="sub">分析需另批补齐文本</span>`}
      ${text && hint && item.verified && html`<span class="sub danger-text">${explain(hint)}</span>`}
      ${item.error && html`<span class="sub">${explain(item.error)}</span>`}
      ${sync && !item.verified && !item.error && html`<span class="sub">${hint?explain(hint):
        item.can_finalize?"本机可发布":item.can_download?"需单独批准":source?"先核对索引与大小":
          item.can_read?"需确认读取":"等待原尝试核对"}</span>`}</td>
    <td data-name="本机 / 远端"><span class="progress-size" title="${item.offset} B / ${amount==null?"未知":amount+" B"}">${transferBytes(item.offset,amount)} / ${transferBytes(amount,item.offset)}</span>
      ${typeof amount==="number" && amount>0 && html`<progress aria-label="${item.name} 本机进度" max="${amount}" value="${item.offset}"></progress>`}
      ${sync?html`<span class="sub">核验 ${bytes(item.verified_bytes)} · 余 ${bytes(item.pending)}</span>`:
        item.download?.checksum?html`<span class="sub">本机 SHA-256 ${hash(item.download.checksum,10)}</span>`:
        item.sha256?html`<span class="sub">SHA-256 ${hash(item.sha256,10)}</span>`:
        item.identity?html`<span class="sub">身份 ${hash(item.identity,10)}</span>`:""}
      ${analysisProgress(item)}</td>
    <td data-name="最近操作">${item.download?html`${operations[item.download.action]}<span class="sub">${time(item.download.at)} · ${item.download.ranges} 段</span>`:
      item.synced_at?html`取回 ${time(item.synced_at)}`:
        item.indexed?"已登记索引":"尚未取回"}
      ${item.saved_at && html`<span class="sub">${item.saved?"加入":"移除"}待办 ${time(item.saved_at)}</span>`}
    </td>
    <td data-name="操作"><div class="task-actions">
      ${(item.can_save || (item.saved && !item.verified)) && button("task-save",item.saved?"移出待办":"加入待办",
        "","small",key,!data.sync_available,"只更改本机待办，未授权联网")}
      ${item.can_read && button("task-read",text?"补齐文本":item.can_collect?(item.offset?"继续取回":"核对取回"):"增量读取",
        "down","small",key,false,text?"从原节点另行读取，保留区间副本":"先核对本次范围和连接预算")}
      ${objectButtons(item)}
      ${link("detail/"+item.run+"/"+pane,item.verified?"查看":"核对","right","text-link small")}
    </div></td>
  </tr>`;
}

/** @param {Dashboard} data @param {SyncPage} model @param {boolean} sync */
export function library(data,model,sync) {
  const root=sync?"sync":"results";
  const other=sync?"results":"sync";
  const totals=model.totals;
  const mode=scope(root,model.mode);
  const picking=sync && mode!=="next" && Boolean(model.run) && model.items.some(f=>f.can_collect);
  const selected=model.run || "";
  const runs=data.runs.filter(r=>!model.project_scope || model.project_scope===r.project_scope);
  return html`<div class="library">
    <div class="sync-intro">
      <div><strong>${sync?"原尝试 → 本机副本":"本机结果索引"}</strong>
        <p>${sync?"加入待办只记录意图。每次联网另行核对，停读后保留进度。":
          "核验来自末次完整读取。远端索引只证明当时的文件身份和大小。"}</p></div>
      <div class="actions">${button("verify","本机自检","shield","small")}
        ${link(other,sync?"结果与检查点":"同步中心","right")}</div>
    </div>
    <div class="file-scope">
      <label>项目登记<select id="file-project">
        ${projectOptions(data,model.project_scope || "")}
      </select></label>
      <label>实验范围<select id="file-run">
        ${option("","全部实验 ("+runs.length+")",selected)}
        ${runs.map(r=>option(r.run,
          r.project+" · "+r.group+" · "+short(r.run,8)+" · "+stamp(r.created_at),selected))}
      </select></label>
      ${model.run || model.project_scope?html`<div class="actions">
        ${model.run && link("detail/"+model.run+"/outputs","查看实验输出","right")}
        ${button("task-clear","清除筛选","","small")}
      </div>`:sync && html`<span class="micro">选取单次实验可批量补齐日志和结果</span>`}
    </div>
    <dl class="summary-strip panel">
      <div><dt>已核验副本</dt><dd>${totals.verified} <small>/ ${totals.total}</small></dd></div>
      <div><dt>已核验字节</dt><dd>${bytes(totals.verified_bytes)}</dd></div>
      <div><dt>未取回字节</dt><dd>${bytes(totals.pending_bytes)}
        ${totals.unknown_sizes>0 && html`<small>另 ${totals.unknown_sizes} 项未知</small>`}</dd></div>
      <div><dt>仅检查点索引</dt><dd>${totals.indexed}</dd></div>
      <div><dt>不可用</dt><dd>${totals.unavailable}</dd></div>
    </dl>
    ${!model.available && html`<p role="alert">本机待办历史无法核对，请先自检。原文件记录仍可查阅。</p>`}
    <div id="transfer" hidden></div>
    <div id="object-checking" class="object-checking" role="status"></div>
    <nav class="tabs" aria-label="文件范围">${Object.entries(sync?syncTabs:resultTabs).map(([k,v])=>html`
      <a href="#${root}/${k}" class="${mode===k?"active":""}" aria-current="${mode===k?"page":"false"}">${v}
        <span class="file-count">${model.counts[k] ?? "—"}</span></a>`)}</nav>
    ${mode==="analysis" && note("这些文件已有完整的原始分段副本，仍需单独核验分析文本。可与「已核验」重叠。首次文本读取请逐项核对。")}
    ${mode==="next" && suggestion(model)}
    ${picking && html`<div class="batch-controls panel">
      <span>本页选择最多 3 项日志或小产物，检查点逐件取回。</span>
      <div class="actions">
        <span aria-live="polite" id="task-count">已选 0 / 3</span>
        ${button("task-batch","核对补齐","down","small",selected,true,"核对原 Attempt 与选择的文件，确认后联网")}
      </div>
    </div>`}
    <div class="panel">
      <div class="spread library-count"><span>${model.count} 项 · 第 ${model.page+1} / ${model.last+1} 页</span>
        <div class="actions">
          ${model.last>0 && [
            button("task-page","上一页","back","small",String(model.page-1),model.page===0),
            button("task-page","下一页","right","small",String(model.page+1),model.page===model.last)
          ]}
        </div>
      </div>
      ${!model.items.length?mode==="next"?null:empty(mode==="saved"?"没有本机待办":
        mode==="analysis"?(model.available?"当前范围没有需要补齐的分析文本":"无法核实哪些分析文本尚待补齐"):"当前范围没有文件",
        mode==="saved"?"在未取回的文件旁选择「加入待办」。恢复连接后仍需明确批准。":"选择其他范围，或在实验详情核对输出策略。","box"):
        html`<div class="table-wrap"><table class="task-table"><thead><tr>
          <th>文件</th><th>实验 / 组</th><th>状态</th><th>本机 / 远端</th><th>最近操作</th><th>操作</th>
        </tr></thead><tbody>${model.items.map(item=>row(data,item,sync,picking))}</tbody></table></div>`}
    </div>
    <p class="micro sync-foot">${icon("shield",14)} 来源限原 Attempt 输出。各项本机进度包含已记录的部分文件，
      已核验表示至少一种副本完成。分析文本单独计数，不能与分段进度相加。截断日志只覆盖封存范围。
      分段取回需另行批准，每次限一份已封存文件，文件上限 16 GiB。</p>
  </div>`;
}

const batchNames={collect:"补齐分析文本",download:"分段取回",finalize:"本机核验发布"};

/** Check the service's batch without deriving eligibility, ordering or costs.
 * @param {SyncPage} model */
export function batch(model) {
  const {recommendation:r,items}=model;
  if (model.mode!=="next" || !r || !Object.hasOwn(batchNames,r.action) ||
      !Number.isSafeInteger(r.bytes) || r.bytes<0 || r.network!==(r.action!=="finalize") ||
      model.count!==items.length || model.counts.next!==items.length || !items.length ||
      items.length>(r.action==="collect"?3:1) || new Set(items.map(i=>i.key)).size!==items.length ||
      (model.run && model.run!==r.run) || !items.every(i=>i.run===r.run && i.attempt===r.attempt &&
        (!model.project_scope || i.project_scope===model.project_scope) &&
        (r.action==="collect"?i.can_collect:r.action==="download"?i.can_download:i.can_finalize))) return null;
  return r;
}

/** @param {SyncPage} model */
function suggestion(model) {
  const r=batch(model);
  if (!r) {
    if (model.recommendation!==null || model.items.length || !model.available)
      return note("无法核对下一批建议，请先重读台账或运行本机自检。","warn");
    return html`<section class="panel pad transfer-suggestion">
      <h2>当前范围暂无适用的下一批</h2>
      <p>只从已有待办或已开始取回的记录中建议。移出待办后不再推荐。冲突、身份待核实或暂不可操作时先核对原记录。
        首次补读分析文本请到「待补分析文本」逐项核对。</p>
    </section>`;
  }
  return html`<section class="panel pad transfer-suggestion" data-batch="${r.action}" aria-labelledby="batch-title">
    <div class="spread"><h2 id="batch-title">建议${batchNames[r.action]} · ${model.items.length} 项</h2>
      <span class="state ${r.network?"warn":"blue"}">${r.network?"需连接原节点":"仅本机"}</span>
    </div>
    <p>原始 Run ${hash(r.run)} · 原始 Attempt ${hash(r.attempt)}</p>
    <div class="spread">
      <div><strong>本窗口网络载荷上限 ${budgetBytes(r.bytes)}</strong>
        <span class="sub">不含协议开销、握手和后续窗口。${r.network?"批准后才连接。":"确认后才会在本机发布。"}</span></div>
      ${button("task-recommend",r.network?"核对本批范围":"核对本机发布","shield","primary",r.run)}
    </div>
    <p class="micro">只建议下列文件。待办和建议均不授予执行许可。核对范围时会重新读取台账，不会自动开始下一批。</p>
  </section>`;
}

/** @param {SyncPage} displayed @param {SyncPage} latest */
export function sameBatch(displayed,latest) {
  const a=batch(displayed),b=batch(latest);
  if (!a || !b || a.run!==b.run || a.attempt!==b.attempt || a.action!==b.action || a.bytes!==b.bytes ||
      displayed.run!==latest.run || displayed.project_scope!==latest.project_scope ||
      displayed.items.length!==latest.items.length) return false;
  return displayed.items.every((item,i)=>{
    const now=latest.items[i];
    return item.key===now.key && item.name===now.name && item.identity===now.identity &&
      item.bytes===now.bytes && item.stamp===now.stamp && item.download?.stamp===now.download?.stamp &&
      item.analysis?.offset===now.analysis?.offset && item.analysis?.verified===now.analysis?.verified;
  });
}

/** @param {SyncPage} model @param {Review} decision */
export function matchesReview(model,decision) {
  const r=batch(model);
  return !!r && r.network && decision.operation===r.action && decision.run===r.run &&
    decision.attempt===r.attempt && decision.host===model.items[0].host &&
    decision.names.length===model.items.length && new Set(decision.names).size===model.items.length &&
    model.items.every(i=>decision.names.includes(i.name)) &&
    (r.action!=="download" || decision.download?.key===model.items[0].key);
}

/** @typedef {{file:Output;run:string;attempt:string}} SelectedObject */
/** @param {SelectedObject} selected */
function objectIdentity({file,run,attempt}) {
  return html`<dl class="facts">
    ${pairRow(kinds[file.kind],file.name)}
    ${pairRow("原始 Run",hash(run,16))}${pairRow("原始 Attempt",hash(attempt,16))}
    ${pairRow("对象键",hash(file.key,16))}${pairRow("封存大小",file.bytes===null?"未知":budgetBytes(file.bytes))}
  </dl>`;
}

/** @param {SelectedObject} selected @param {boolean} publish */
export function checkObject(selected,publish) {
  if (publish) return open("本机核验发布",html`${objectIdentity(selected)}
      ${note("从已保留分段核验并组装本机副本，可能耗时并占用磁盘空间。仅在私有控制根中发布，不连接远端。","warn")}`,
    "核验并发布","primary","我已核对原始尝试、对象和本机保存范围。");
  return open("离线核对一个对象",html`${objectIdentity(selected)}
    ${note("本次只检查选中的文件。会按块重读本机各段证据和已发布副本，单个对象最大 16 GiB。大文件会占用磁盘读取带宽，可能耗时较长。","warn")}
    <p>仅核对本机记录和已有的生成端声明。不连接远端、不批准传输、不发布副本，也不加载模型或续训。</p>`,
    "开始本机检查");
}

const transferStates={
  INDEXED:"仅有索引",PARTIAL:"已取回部分分段",RECEIVED:"分段已收齐，尚未封存",
  SEALED:"已封存，未完成发布记录",VERIFIED:"发布副本已核验",DAMAGED:"分段或副本核验失败"
};
const claimStates={
  NOT_APPLICABLE:"不适用",ABSENT:"没有声明，未比对",PENDING:"指标或原始文件尚未收齐，未完成比对",
  MATCH:"与同次实验的指标声明一致",MISMATCH:"与生成端声明冲突",INVALID:"生成端声明无效"
};
const nextSteps={
  REVIEW_DOWNLOAD:"如需继续取回，请重新核对分段范围并另行批准。",
  REVIEW_FINALIZE:"可单独审阅本机核验发布的范围和成本。",
  REVIEW_METRICS:"请核对同次实验的 metrics.json 分析文本，补齐读取需要另行批准。",
  REVIEW_IDENTITY:"请先重新核对原始尝试与节点身份。",
  CHECK:"请保留现有副本和证据，先人工核查异常。",
  NONE:"本次核对没有建议的后续操作。"
};
/** @type {Record<string,string>} */
const healthErrors={
  OBJECT_AUTHORITY:"原分段授权证据无法核实。",DESTINATION_CONFLICT:"发布位置与已有文件冲突。",
  UNSAFE_PATH:"本机存储路径异常。",LOCAL_STORAGE_LOW:"本机可用空间不足。",LOCAL_IO:"本机读写异常。",
  CURSOR_CORRUPT:"分析文本的进度记录无法核实。",PRIVATE_INPUT:"不能安全核验此项输入。",
  IDENTITY_INVALIDATED:"原节点的身份记录已失效。",UNAVAILABLE:"上次取回不可用。"
};
/** @param {string} code */
function healthError(code) {
  const reason=healthErrors[code] || explain(code);
  return reason===code?code:reason.replace(/。$/,"")+" · "+code;
}

/** @param {SelectedObject} selected @param {ObjectHealth} h */
export function objectReport(selected,h) {
  const {file,run,attempt}=selected;
  if (!h || h.format!=="object-health-1" || h.run!==run || h.attempt!==attempt || h.key!==file.key ||
      h.kind!==file.kind || h.bytes!==file.bytes || h.offset+h.remaining!==h.bytes ||
      !Object.hasOwn(transferStates,h.transfer) || !Object.hasOwn(claimStates,h.claim) ||
      !Object.hasOwn(nextSteps,h.next) || ![h.bytes,h.offset,h.ranges,h.remaining].every(n=>Number.isSafeInteger(n) && n>=0) ||
      ![h.required_bytes,h.shortfall_bytes].every(n=>n===null || Number.isSafeInteger(n) && n>=0) ||
      !(h.range_error===null || Number.isSafeInteger(h.range_error) && h.range_error>0) ||
      !(h.sha256===null || typeof h.sha256==="string" && /^[a-f0-9]{64}$/.test(h.sha256)) ||
      ![h.error,h.source_error].every(c=>c===null || typeof c==="string" && /^[A-Z][A-Z0-9_]{1,79}$/.test(c))) {
    throw new LocalError("OBJECT_CHANGED");
  }
  const conflict=h.claim==="INVALID" || h.claim==="MISMATCH";
  return open("单对象离线核对结果",html`<section class="object-report">
    <div class="object-outcome">
      <div><span class="micro">分段与本机副本</span>
        <strong class="${h.transfer==="DAMAGED"?"danger-text":""}">${transferStates[h.transfer]}</strong></div>
      <div><span class="micro">生成端声明</span><strong class="${conflict?"danger-text":""}">${claimStates[h.claim]}</strong></div>
    </div>
    ${h.error && note((h.range_error===null?"":"第 "+h.range_error+" 段 · ")+healthError(h.error),"bad")}
    ${h.source_error && note("上次下载记录 · "+healthError(h.source_error)+"。仅反映上次操作，当前节点状况未知。","warn")}
    <p>${nextSteps[h.next]}</p>
    <dl class="facts">
      ${pairRow("本机分段",h.ranges+" 段 · "+budgetBytes(h.offset)+" / "+budgetBytes(h.bytes))}
      ${pairRow("余量",budgetBytes(h.remaining))}
      ${h.required_bytes!==null && pairRow("所需空间",budgetBytes(h.required_bytes))}
      ${h.shortfall_bytes!==null && pairRow("空间缺口",budgetBytes(h.shortfall_bytes))}
      ${h.sha256 && pairRow("SHA-256",hash(h.sha256,18))}
      ${pairRow("原始 Run",hash(h.run,16))}${pairRow("原始 Attempt",hash(h.attempt,16))}
      ${pairRow("对象键",hash(h.key,16))}
    </dl>
    ${note("仅反映本次本机读取。未连接远端、批准或发布。核验无法证明文件可以安全加载。")}
  </section>`);
}

const labels={environment:"环境",model:"模型",dataset:"数据集",directory:"待分类目录"};

/** @param {Dashboard} data @param {ResourceEntry} r */
function resourceRow(data,r) {
  const node=data.nodes.find(n=>n.key===r.host);
  const env=r.category==="environment";
  const runtime=env?node?.environments.find(e=>e.name===r.name):null;
  const evidence=runtime?.runtime;
  const history={SAME:"身份一致",CHANGED:"身份或声明已变",UNKNOWN:"待比对",MISSING:"已移除"};
  const changes=r.uses.filter(u=>u.comparison==="CHANGED").length;
  return html`<tr>
    <td data-name="资源"><strong>${r.name}</strong>
      <div class="micro">${labels[r.role]}${r.inferred?" · 据历史用途":""}</div>
      ${link("nodes/"+r.host,nodeName(data,r.host),"nodes")}
    </td>
    <td data-name="版本与说明">
      ${r.version?html`<b class="asset-version">${r.version}</b>`:html`<span class="micro">未标记版本</span>`}
      ${runtime && html`<div>${runtime.kind || "解释器"} ${runtime.python?" · Python "+runtime.python:""}</div>
        ${runtime.torch && html`<div>Torch ${runtime.torch}</div>`}
        ${runtime.cooperative && html`<span class="micro">协作环境</span>`}`}
      ${r.note && html`<p class="asset-note">${r.note}</p>`}
      <details><summary>登记与基线</summary>
        <div>登记于 ${time(r.registered,true)}</div>
        <div>基线 ${r.baseline?hash(r.baseline):"未设置"}</div>
      </details>
    </td>
    <td data-name="最近核验">
      <div class="inline">${r.identity?status(r.fresh?"FRESH":"STALE",r.fresh?"近期核验":"历史调查"):
        status("UNKNOWN",node?.error==="IDENTITY_UNVERIFIED"?"身份待核对":"缺少可用调查")}
        ${r.comparison==="CHANGED"?status("FAILED","偏离基线"):r.comparison==="SAME"?
          status("SUCCEEDED","符合基线"):r.comparison==="UNKNOWN"?status("UNKNOWN","基线待比对"):""}</div>
      <div class="micro">${time(r.observed,true)}</div>
      ${r.identity && html`<div>${hash(r.identity)}</div>`}
      ${runtime?.drift && status("FAILED","与运行时不同")}
      ${evidence && html`<div>${link("detail/"+evidence.run,"启动回执 · "+evidence.python,"right")}</div>`}
    </td>
    <td data-name="关联实验">
      ${r.uses.length?html`<details class="asset-uses"><summary>${r.uses.length} 次使用</summary>
        ${r.uses.map(u=>{
          const run=data.runs.find(item=>item.run===u.run);
          return html`<div>${link("detail/"+u.run,(run?.group || "实验")+" · "+short(u.run,6))}
            <div class="micro">${labels[u.kind]} · ${history[u.comparison]} · ${time(run?.started_at || null)}</div></div>`;
        })}
      </details>`:html`<span class="micro">暂无使用记录</span>`}
      ${changes>0 && status("STALE",changes+" 次与当前不同")}
    </td>
    <td data-name="操作"><div class="asset-buttons">
      ${button("describe-resource","编辑标注","","small",r.key,!r.available)}
      ${r.role!=="directory" && button("resource-draft","用于草稿","plus","small subtle",r.key,
        !data.projects.length || !node?.configured || r.comparison==="CHANGED",
        "复制节点和资源选择到新建实验，不会提交")}
    </div>${!r.available && status("UNKNOWN","标注不可用")}</td>
  </tr>`;
}

/** @param {Dashboard} data @param {ResourceFilter} filters */
export function resourceRows(data,filters) {
  const q=filters.query.trim().toLowerCase();
  const rows=data.resources.filter(row=>(!filters.node || row.host===filters.node) &&
    (!filters.kind || row.role===filters.kind || (filters.kind==="changed" &&
    (row.comparison==="CHANGED" || row.uses.some(u=>u.comparison==="CHANGED")))) &&
    [row.name,row.version,row.note,labels[row.role]].some(v=>v.toLowerCase().includes(q)));
  return html`<div class="asset-result"><span class="micro" role="status">显示 ${rows.length} / ${data.resources.length} 项</span>
    ${link("nodes","核对节点与调查","refresh")}</div>
    <div class="table-wrap"><table class="resource-table">
    <thead><tr><th>资源与节点</th><th>版本与说明</th><th>最近核验</th><th>关联实验</th><th>操作</th></tr></thead>
    <tbody>${rows.map(row=>resourceRow(data,row))}</tbody></table></div>
    ${!rows.length && (data.resources.length?empty("没有匹配项","可更改类型、节点或搜索词。","source"):
      empty("暂无可用资源","在节点页核对本机登记，或按下方流程添加目录和环境。","nodes"))}`;
}

/** @param {Dashboard} data @param {ResourceFilter} filters */
export function resources(data,filters) {
  const total=data.resources.filter(r=>r.category==="environment").length;
  return html`<section class="resource-directory">
    <div class="section-heading"><div><h2>数据集、模型与环境</h2>
      <span class="micro">${total} 个环境　${data.resources.length-total} 个目录　·　按节点区分同名资源</span>
      <p class="micro">每台节点可登记 ${data.compatibility.research.resource_directories_per_host} 个数据集或模型目录，每次实验合计最多引用 ${data.compatibility.research.references_per_experiment} 个。</p></div>
      ${link("projects","项目与源码","source")}</div>
    <div class="panel">
      <form id="asset-filter" class="asset-filter">
        <label>搜索资源<input type="search" name="query" maxlength="80" value="${filters.query}"
          autocomplete="off" placeholder="别名、版本或本机备注"></label>
        <label>资源类型<select name="kind">${option("","全部类型",filters.kind)}
          ${Object.entries(labels).map(([key,name])=>option(key,name,filters.kind))}
          ${option("changed","存在身份差异",filters.kind)}</select></label>
        <label>所属节点<select name="node">${option("","全部节点",filters.node)}
          ${data.nodes.map(n=>option(n.key,nodeName(data,n.key),filters.node))}</select></label>
        ${button("clear-resources","清空筛选","","small")}
      </form>
      <div id="asset-list">${resourceRows(data,filters)}</div>
    </div>
    <details class="asset-help panel"><summary>如何登记、换版和复核</summary>
      <p>通过本机 <code>research config-copy --host</code> 导出节点声明副本，填写目录别名或解释器前缀。
        通过 <code>research configure --stage</code> 暂存修改，回到项目页核对差异后确认。路径只在本机文件里填写。</p>
      <p>在节点页单独批准刷新，再检查目录身份、环境指纹和关联实验。编辑标注可设置本机版本、备注和比对基线。
        改指其他位置会生成新的登记项。用于草稿只填入本机表单，仍需规划和提交审批。</p>
    </details>
    <p class="micro sync-foot">目录身份不证明文件内容或数据划分相同。版本由你填写。环境指纹来自静态调查，实际解释器以启动回执为准。</p>
  </section>`;
}
