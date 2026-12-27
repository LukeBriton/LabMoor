// Markup is constructed from static template parts and escaped substitutions only.
class Fragment {
  /** @param {string} text */
  constructor(text) { this.text = text; }
}
/** @param {unknown} value @returns {string} */
function escape(value) {
  if (value instanceof Fragment) return value.text;
  if (Array.isArray(value)) return value.map(escape).join("");
  if (value === null || value === undefined || value === false) return "";
  return String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
}

/** @param {TemplateStringsArray} pieces @param {...unknown} items */
export function html(pieces, ...items) {
  return new Fragment(pieces.reduce((result, piece, i) => result + piece + escape(items[i]), ""));
}

/** @param {Element} element @param {Fragment} content */
export function mount(element, content) {
  element.innerHTML = content.text;
}

/** @param {string} id */
export function byId(id) {
  const node = document.getElementById(id);
  if (!node) throw new Error("Missing interface element");
  return node;
}

/** @type {Record<string,string>} */
const paths = {
  home:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  plus:"M12 5v14M5 12h14",
  run:"M6 4l13 8-13 8z",
  flask:"M9 3h6M10 3v6l-6 10q-1 2 2 2h12q3 0 2-2L14 9V3M7.6 13h8.8M10 17h.1M14 18h.1",
  chart:"M4 4v16h16M8 15l4-6 3 3 6-8",
  compare:"M3 18h18M5 14V8h3v6zM11 14V3h3v11zM17 14v-4h3v4z",
  nodes:"M3 4h18v6H3zM3 14h18v6H3zM7 7h.1M7 17h.1M16 7h1M16 17h1",
  source:"M3 6a2 2 0 012-2h5l2 3h7a2 2 0 012 2v9a2 2 0 01-2 2H5a2 2 0 01-2-2zM3 10h18",
  help:"M3 4q5-2 9 1 4-3 9-1v15q-5-2-9 1-4-3-9-1zM12 5v15",
  check:"M5 12l4 4L19 6",
  clock:"M21 12a9 9 0 11-18 0 9 9 0 0118 0M12 7v5l3 2",
  pulse:"M2 12h5l3-8 4 16 3-8h5",
  arrow:"M5 12h14m-6-6 6 6-6 6",
  right:"M9 6l6 6-6 6",
  back:"M20 12H4m6-6-6 6 6 6",
  refresh:"M20 10a8.3 8.3 0 00-14-4L3 9M3 4v5h5M4 14a8.3 8.3 0 0014 4l3-3m0 5v-5h-5",
  search:"M17.5 10.5a7 7 0 11-14 0 7 7 0 0114 0M16 16l5 5",
  warning:"M12 3 2 20h20L12 3zM12 9v4m0 3v.1",
  box:"M12 3 3 8v9l9 5 9-5V8zM12 22V12M3 8l9 4 9-4M7.5 5.5l9 4.5",
  close:"M6 6l12 12M18 6 6 18",
  copy:"M8 8h12v13H8zM4 16V3h11",
  down:"M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
  menu:"M3 6h18M3 12h18M3 18h18",
  chip:"M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  log:"M3 4h18v16H3zM7 9l3 3-3 3m6 0h4",
  shield:"M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8 12l3 3 5-6",
  info:"M21 12a9 9 0 11-18 0 9 9 0 0118 0M12 11v5m0-9v.1",
  stop:"M6 6h12v12H6z",
  settings:"M3 6h4m4 0h10M3 12h10m4 0h4M3 18h4m4 0h10M7 4h4v4H7zM13 10h4v4h-4zM7 16h4v4H7z",
  list:"M8 6h13M8 12h13M8 18h13M3 6h.1M3 12h.1M3 18h.1"
};

/** @param {string} name @param {number} [size] */
export function icon(name, size = 17) {
  return html`<svg width="${size}" height="${size}" viewBox="0 0 24 24" class="icon"
    stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"
    fill="none" aria-hidden="true"><path d="${paths[name] || paths.info}"></path></svg>`;
}

/** @param {string} action @param {string} label @param {string} [glyph]
 * @param {string} [kind] @param {string} [value] @param {boolean} [disabled] @param {string} [hint] */
export function button(action, label, glyph="", kind="", value="", disabled=false, hint="") {
  return html`<button type="button" class="btn ${kind}" data-action="${action}" data-value="${value}"
    title="${hint || label}" ${disabled ? "disabled" : ""}>${glyph && icon(glyph)}${label}</button>`;
}

/** @param {string} href @param {string} text @param {string} [glyph] @param {string} [kind] */
export function link(href, text, glyph="", kind="text-link") {
  return html`<a href="#${href}" class="${kind}">${glyph && icon(glyph)}${text}</a>`;
}

/** @param {string} message @param {string} [kind] */
export function note(message, kind="info") {
  return html`<div class="note ${kind}">${icon(kind==="bad" || kind==="warn" ? "warning":"info")}
    <span>${message}</span></div>`;
}

/** @param {string} title @param {string} detail @param {string} [glyph] */
export function empty(title, detail, glyph="box") {
  return html`<div class="empty">${icon(glyph,25)}<strong>${title}</strong><span>${detail}</span></div>`;
}

/** @type {Record<string,[string,string]>} */
const states = {
  FRESH:["观测有效","good"], STALE:["观测过期","warn"], UNREACHABLE:["连接失败","bad"],
  NEVER_OBSERVED:["尚未回读","muted"],UNKNOWN:["状态未知","warn"],
  SUCCEEDED:["已完成","good"],RUNNING:["运行中","blue"],STARTING:["启动中","blue"],
  DRAFT:["离线草稿","muted"],ACCEPTED:["已接收 · 待确认启动","warn"],ARCHIVED:["已归档","muted"],
  REJECTED:["已拒绝","bad"],NOT_SENT:["未发送","muted"],FAILED:["失败","bad"],
  CANCELLED:["已取消","muted"],CANCEL_REQUESTED:["已请求取消","warn"],
  VERIFIED:["已核验","good"],AMBIGUOUS:["提交待核对","warn"],PREPARING:["准备中","blue"],
  BLOCKED:["不可放置","bad"],ELIGIBLE:["可放置","good"],WAITING:["等待资源","warn"],
  IN_FLIGHT:["发送待核对","warn"], DRIFT:["身份变化","bad"], UNCERTAIN:["待核对","warn"],
  READY:["待确认","blue"],EXPIRED:["已过期","muted"],RECHECK:["需重评","warn"]
};

/** @param {string} code @param {string} [label] */
export function status(code, label="") {
  const [text, tone] = states[code] || [code,"muted"];
  return html`<span class="state ${tone}" title="${code}">${label || text}</span>`;
}

/** @param {RunRow} row */
export function localRefusal(row) {
  if (!row.reconciled) return "";
  switch (row.error) {
    case "RUNNER_VRAM_LOW":return "显存不足 · 未受理";
    case "RUNNER_GPU_BUSY":return "GPU 忙 · 未受理";
    case "SUBMIT_NOT_DELIVERED":return "提交未送达";
    default:return "已核销 · 未受理";
  }
}

/** @param {RunRow} row */
export function runState(row) {
  const key = ["AMBIGUOUS","IN_FLIGHT","PREPARING"].includes(row.phase) ? row.phase :
    row.held && row.control === "CANCEL_REQUESTED" ? row.control :
    row.held && row.attempt_stage==="ACCEPTED" ? "ACCEPTED" :
    row.needs_check ? "UNCERTAIN" : row.execution;
  return status(key,localRefusal(row));
}

/** @param {Dashboard} data @param {string} key */
export function nodeName(data,key) {
  const node = data.nodes.find(item => item.key === key);
  return node ? "节点 " + String(node.number).padStart(2,"0") : "原节点 · " + key.slice(0,6);
}

/** @param {Device} card */
export function gpuName(card) { return "GPU · " + card.suffix; }

/** @param {Dashboard} data @param {Placement} item */
export function placement(data,item) {
  return nodeName(data,item.host)+" / "+(item.devices.map(gpuName).join(", ") || "CPU");
}

const BYTE_UNITS=["B","KiB","MiB","GiB","TiB"];

/** @param {ByteCount|null|undefined} n */
export function bytes(n) {
  if (n == null) return "—";
  if (typeof n==="string") return n+" B";
  if (n < 1024) return n+" B";
  const unit = Math.min(Math.floor(Math.log(n)/Math.log(1024)), 4);
  return (n/1024**unit).toFixed(1).replace(/\.0$/,"")+" "+BYTE_UNITS[unit];
}

/** Show exact thresholds, and keep close balances distinct after rounding.
 * @param {ByteCount} n @param {ByteCount} [compare] */
export function budgetBytes(n,compare) {
  if (typeof n==="string") return bytes(n);
  if (!Number.isSafeInteger(n)) return "约 "+bytes(n);
  if (n<1024 || (compare!==undefined && (n===compare || bytes(n)!==bytes(compare)))) return bytes(n);
  const tail=n%1024;
  for (let i=BYTE_UNITS.length-1;i>0;i--) {
    const whole=(n-tail)/1024**i;
    if (Number.isInteger(whole) && whole<10000) {
      return whole.toLocaleString("en-US")+" "+BYTE_UNITS[i]+(tail?" + "+tail+" B":"");
    }
  }
  return n.toLocaleString("en-US")+" B";
}

/** Keep unequal transfer amounts distinct even when a short unit would round them together.
 * @param {ByteCount|null|undefined} n @param {ByteCount|null|undefined} compare */
export function transferBytes(n,compare) {
  if (n==null || compare==null) return bytes(n);
  // Before the first segment, make the published size precise at the download limit too.
  return budgetBytes(n,compare===0?undefined:compare);
}

/** @param {number|null|undefined} n */
export function mib(n) { return n==null ? "—" : n.toLocaleString("en-US")+" MiB"; }

/** @param {string|null|undefined} s @param {number} [length] */
export function short(s, length=10) { return s ? s.slice(0,length) : "—"; }

/** @param {string|null|undefined} value @param {number} [length] */
export function hash(value,length=12) {
  return value ? html`<button class="hash" type="button" data-action="copy"
    data-value="${value}" aria-label="复制 ${short(value,length)}" title="${value}">${short(value,length)}${icon("copy",13)}</button>` :
    html`<span class="muted">—</span>`;
}

let offset = 8;
export function zone() { return offset ? "UTC+8":"UTC"; }
export function toggleZone() { offset = offset ? 0 : 8; }

/** @param {TimeValue|undefined} value @param {boolean} [long] */
export function stamp(value,long=false) {
  if (!value) return "—";
  const ms = Date.parse(value);
  if (!Number.isFinite(ms)) return "—";
  const iso = new Date(ms+offset*3600000).toISOString();
  return iso.slice(long ? 0 : 5,long ? 19 : 16).replace("T"," ");
}

/** @param {TimeValue} value @param {boolean} [long] */
export function time(value,long=false) {
  return html`<time datetime="${value || ""}" title="${value || "无时间记录"}">${stamp(value,long)}</time>`;
}

/** @param {number} seconds */
export function runtimeLimit(seconds) {
  return seconds===0 ? "不限时" : seconds+" 秒";
}

/** @param {MaybeNumber} seconds @param {boolean} reversed */
export function elapsed(seconds,reversed) {
  if (reversed) return "时序待核实";
  if (seconds===null) return "—";
  if (seconds===0) return "同秒内";
  const m = Math.floor(seconds / 60);
  return m ? m + " 分 " + seconds%60 + " 秒" : seconds + " 秒";
}

/** @param {unknown} value */
export function metricLabel(value) {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return Math.abs(value) > 0 && Math.abs(value) < 0.0001 ? value.toExponential(3) :
    Number(value.toFixed(5)).toLocaleString("en-US",{maximumFractionDigits:5});
}

/** @param {unknown} value */
export function percent(value) {
  if (typeof value!=="number" || !Number.isFinite(value)) return "—";
  return value>=0 && value<=1 ? (100*value).toFixed(2)+"%" : metricLabel(value);
}

/** @type {Record<string,string>} */
const errors = {
  BROWSER_CHANGED:"记住此浏览器的授权已失效。请从原启动入口重新配对。",
  BROWSER_STORAGE:"此浏览器无法使用已保存的访问设置。请从原启动入口重新配对。",
  PAIRING_DENIED:"此启动页已使用或配对值无效。请从本机终端重新配对。",
  SESSION_REQUIRED:"当前页签没有有效会话。请从本机终端重新配对。",
  PAIRING_EXPIRED:"启动页已过期。请在三分钟内打开新的配对页。",
  CONNECTION_LOST:"本机控制端连接中断。请先查看实验记录，再核对原 Attempt，避免重复提交。",
  APPROVAL_CLOSED:"本次确认已失效。请先检查台账里的原实验记录。",
  APPROVAL_EXPIRED:"确认已过期。重新读取观测并生成计划。",
  OBSERVATION_EXPIRED:"放置依据已过期。请刷新相关节点，重新预览并核对变更。",
  REVIEW_REQUIRED:"来源、观测、占用或游标有变化，请重新预览。",
  OBSERVATION_REPLACED:"候选节点的观测或关联已变化。请重新评估，核对新的放置。",
  PAUSED_SELECTION:"所选节点的身份待核实。请先核对原连接，或明确移除该候选并重新选择可用资源。",
  NO_CANDIDATES:"请至少选择一个已登记的候选节点。",
  LOCAL_DRAFT:"离线草稿 · 等待人工评估",
  RESERVATIONS_UNKNOWN:"预留情况待核对",
  SYNC_HISTORY:"本机同步待办无法通过核验，原文件记录仍然保留。",
  SYNC_CHANGED:"同步待办已更新，请重新读取台账。",
  ROUTE_UNAVAILABLE:"未登记或已撤回该路线，请核对原部署。",
  ROUTE_CHANGED:"路线或凭据绑定已变化。请在可信终端重新核对。",
  ROUTE_HISTORY:"路线证据缺失或不一致，已停止。请保留原实验记录。",
  ROUTE_BLOCKED:"该路线上次核对未通过或结果不明，已停止使用。",
  ROUTE_TRUST:"独立 SSH 信任文件与指定端点不符，已停止。",
  SYNC_UNAVAILABLE:"请先核对原尝试和文件状态。",
  OBJECT_UNAVAILABLE:"原回执缺少可用文件，或大小超出分段取回范围。",
  OBJECT_CHECKSUM:"文件内容校验失败。保留原始证据，等待人工核实。",
  CHECKPOINT_DECLARATION:"同一次实验的 metrics.json 中，检查点大小或摘要声明格式错误。请保留原始证据。",
  CHECKPOINT_MISMATCH:"检查点与本次实验的指标声明不一致。请勿使用副本，先核对生成端与已取回分段。",
  OBJECT_SOURCE_CHANGED:"来源已变化，已停止续传。请核对原文件的身份、大小和时间。",
  OBJECT_LENGTH:"区间长度与请求不符。请先检查网络和原始文件。",
  OBJECT_EVIDENCE_CHANGED:"本机分段或双流证据不匹配，请核对私有控制根。",
  OBJECT_EVIDENCE:"分段取回记录或本机文件核对失败。请保留原件。",
  OBJECT_HISTORY:"取回进度与审计不一致，已停止传输。",
  OBJECT_CHANGED:"取回进度已发生变化，请重读台账。",
  OBJECT_RECEIPT_CHANGED:"原始终态回执或文件清单已变化，已停止读取。",
  OBJECT_DEPLOYMENT_CHANGED:"原始部署已变化，已停止读取。",
  OBJECT_NODE_CHANGED:"未确认原物理节点，已停止读取。",
  OBJECT_PATH_CHANGED:"受管目录或文件身份已变化，已停止读取。",
  OBJECT_OUTPUT_UNSAFE:"文件类型、所有者、权限或链接不符合要求。",
  LOCAL_OBJECT_CHANGED:"本机副本发生变化，请核对原始证据。",
  LOCAL_STORAGE_LOW:"本机空间不足，请为传输证据和完整副本预留空间。",
  DESTINATION_CONFLICT:"本机目标已存在。保留原文件，停止发布。",
  INCOMPLETE_DOWNLOAD:"本机分段尚未收齐，不能发布。",
  LOCAL_FINALIZE_REQUIRED:"分段已收齐，可以在本机核验发布。",
  SERIES_ACTIVE:"有分段任务仍在进行，请先暂停该任务。",
  RETRY_UNSAFE:"只有已核实失败、被拒绝或已取消的原尝试可以准备重试。请先核对原状态。",
  ACTIVE_EXPERIMENT:"仍有资源预留的实验不能归档。",
  ANNOTATION_HISTORY:"整理记录无法通过核验。原实验记录仍可查阅。",
  ANNOTATION_CHANGED:"整理信息已更改，请重新读取台账。",
  INVALID_ANNOTATION:"请核对标签和备注。不要输入路径、换行、尖括号或私有标识。",
  OFFLINE_DEVICE:"离线草稿不能绑定实体卡。请改为由控制端选择，待联网后再核对设备。",
  NO_REGISTERED_INPUTS:"所选节点中没有一台同时登记了该环境及全部资源。请核对节点与引用。",
  PLAN_CLOSED:"计划已移出或已重新评估。请重读台账查看后继计划。",
  MATRIX_HISTORY:"矩阵成员或关闭记录无法完整核对。请保留原台账，运行本机自检，不要补发或覆盖。",
  PLAN_USED:"该计划已有实验记录。请在原 Run 中核对进度。",
  DRAFT_CHANGED:"草稿的源码或关联已变更。原计划保留，请先查看配置并核对来源，再生成新预览。",
  APPROVAL_MISMATCH:"确认摘要不匹配，请重新预览。",
  CONTROLLER_BUSY:"另一项操作正在写入台账，请等它完成后再检查记录。",
  SSH_TIMEOUT:"SSH 响应超时。远端状态仍需核对，请勿另行提交。",
  SSH_TRUST_AUTH_OR_CONNECTION_FAILED:"SSH 的身份、认证或连接检查失败。请在控制端核对原有信任绑定。",
  NVIDIA_DRIVER_LIBRARY_MISMATCH:"NVIDIA 驱动与用户态库不匹配，当前无法核实显卡。",
  NOT_FOUND:"节点未返回可用的 NVIDIA 工具。",
  NOT_AUTHORIZED:"未获准执行该操作。",
  NO_PLACEMENT:"没有满足当前条件的节点，请检查候选详情。",
  IDENTITY_INVALIDATED:"原主机身份绑定已变化，需在控制端核对。",
  IDENTITY_UNVERIFIED:"此节点的信任未核实，已停止连接。",
  UNKNOWN_HOST:"未找到原节点。请核对当前控制端和私有库存。",
  TRUST_UNAVAILABLE:"信任文件不可用。请核对文件独立性、可读性和原有绑定。",
  CREDENTIAL_UNAVAILABLE:"原 SSH 身份引用不可用。请在控制端核对。",
  PREPARATION_ABORTED:"本机已明确释放未发送的预留。",
  OBSERVATION_MISSING:"尚无系统观测",
  DEPLOYMENT_BUSY:"该部署仍有实验占用。请先核对原实验，全部结束后再核算。",
  MEASURE_LIMIT:"当前部署超过整批核算上限。保留已核验的记录，新增作业按回执计入存储预算。",
  MEASUREMENT_CONFLICT:"留存核算与账本记录不符。请保留证据并核对。",
  MEASURE_MEASURE_LIMIT:"受管目录超出核算范围，未写入部分统计。",
  MEASURE_UNEXPECTED_OBJECT:"部署目录包含未知对象。已停止统计，未改动任何文件。",
  MEASURE_RECEIPT_CONFLICT:"回执与实验台账不一致。请核对原始 Attempt。",
  CHECKPOINT_CHANGED:"检查点身份或原实验记录不匹配，请重读本机台账并核对封存回执。",
  LOCATION_CONFLICT:"本机位置记录与原提交不一致，已保留现有文件。请检查控制端的私有记录。",
  RESOURCE_DIRECTORY_LIMIT:"模型和数据集目录合计超过当前节点登记上限。请核对资源表。",
  SURVEY_RESULT_LIMIT:"本次完整核验的目录证据超出回执上限。未采用部分结果，请复核登记范围。",
  SURVEY_REQUIRED:"需要核验环境和存储",
  STORAGE_UNAVAILABLE:"本次无法检查受管根目录，请确认路径权限后刷新节点。",
  ACL_UNKNOWN:"无法核实目录访问控制列表。",
  MOUNT_UNKNOWN:"无法核实目录所在的挂载。",
  ENOENT:"指定位置不存在，请核对原关联。",
  EPERM:"账号没有所需的操作权限。",
  EACCES:"账号无权访问指定位置。",
  ELOOP:"无法安全解析符号链接。",
  ENOTDIR:"指定位置不是目录。",
  UNSAFE_STORAGE:"根目录的所有权、写入权限或挂载类型不符合部署要求。",
  STORAGE_LOW:"可用磁盘空间不足，无法预留日志和实验产物。",
  RESOURCE_CHANGED:"远端输入与已确认的物理目录身份不符。",
  INVALID_OBSERVATION:"观测内容不完整或格式异常，请重新核验该节点。",
  INVALID_OBSERVATION_SET:"请选择 1 至 3 个不同的已配置节点，仅可刷新硬件或关联环境。",
  SURVEY_STALE:"环境观测已过期",
  ENVIRONMENT_UNAVAILABLE:"没有匹配且核验通过的环境",
  ENVIRONMENT_REQUIRED:"启用 GPU 或导入模块前，请选择既有环境。",
  CHECKED_INPUT_CHANGED:"自检后源码、设置或候选登记已变化。未保存，请重新核对配置。",
  PYTHON_ENTRY:"至少选择一个已登记的 Python 入口文件。",
  RESOURCE_MISSING:"缺少所选资源",
  TORCH_UNAVAILABLE:"未找到 PyTorch",
  STALE:"系统观测已过期",
  ASSOCIATION_MISSING:"请先通过 CLI 关联配置。",
  RUNNER_MISSING:"尚未部署 Runner",
  RUNNER_CHANGED:"Runner 或存储绑定已变化",
  INVALID_DESCRIPTION:"说明和标签请使用简短的可打印文字，不能包含路径、尖括号或斜杠。",
  PAIR_REQUIRED:"请按顺序选择同一节点的不同物理卡，或全部由控制端选择。",
  RUNNER_GPU_COUNT:"该节点的 Runner 无法提供所需卡数。双卡需要 3.4 或更新版本，三至八卡需要 3.5。",
  RUNNER_MEMORY_LIMIT:"该节点的 Runner 单作业上限为 8 GiB。可保留草稿，超过此值需要 3.5。",
  RUNNER_UTILIZATION_LIMIT:"该节点无法强制执行当前 GPU 利用率上限。",
  RUNNER_LOG_LIMIT:"该节点的 Runner 每路日志上限为 64 MiB。",
  RUNNER_ARTIFACT_LIMIT:"该节点的 Runner 结果合计上限为 16 MiB。",
  RUNNER_REFERENCE_LIMIT:"该节点的 Runner 每次最多引用 8 个目录。",
  ENVIRONMENT_DIRECTORY_LIMIT:"环境数超过本机登记上限。",
  LIMIT_MEMORY_MIB:"主机内存超过本机上限。请检查「资源上限」。",
  LIMIT_CPU:"CPU 核数超过本机上限。",
  LIMIT_GPU_COUNT:"显卡数超过本机上限。",
  LIMIT_MIN_FREE_MIB:"每卡显存预算超过本机上限。",
  LIMIT_SECONDS:"请在本机允许的范围内指定时限。",
  LIMIT_LOG_MIB:"每路日志超过本机上限。",
  LIMIT_ARTIFACT_MIB:"结果文件合计超过本机上限。",
  RUNNER_CPU_LIMIT:"该节点仍用 research-3.1，每项最多 2 核。更多核数需要 3.2 或更新版本。",
  RUNNER_TIME_LIMIT:"原 Runner 仅接受 1 至 7,200 秒。不限时或更长任务需要 research-3.3 或更新版本。",
  RUNNER_GPU_LIMIT:"旧 Runner 要求已用显存不超过 1,024 MiB、利用率不超过 5% 且无计算进程。",
  RESOURCE_POLICY_CHANGED:"资源调度规则已更新。请重新评估并核对放置。",
  GPU_CONTROL_UNAVAILABLE:"缺少受支持的 GPU 进程控制",
  CPU_RESERVED:"扣除已有预留后，逻辑 CPU 数不足",
  CPU_CAPACITY:"CPU 声明超过节点总量",
  CPU_UNKNOWN:"CPU 数量未知",
  MEMORY_RESERVED:"扣除已有预留后，主机内存不足",
  MEMORY_CAPACITY:"内存声明超过节点总量",
  MEMORY_UNKNOWN:"主机内存未知",
  GPU_RESERVED:"已有预留暂不可共用，请先核对任务状态和 Runner 版本",
  VRAM_RESERVED:"扣除本控制器的显存预留后，剩余额度不足",
  GPU_COUNT:"显卡数量不足",
  GPU_NOT_FOUND:"未观测到指定的物理显卡",
  GPU_CAPACITY_UNKNOWN:"显卡容量信息不完整",
  GPU_IDENTITY_CHANGED:"原物理显卡身份已变化",
  GPU_IDENTITY_CONFLICT:"多个节点报告了同一物理设备",
  GPU_UNAVAILABLE:"显卡不可用",
  GPU_UNKNOWN:"显卡观测未知",
  VRAM_LOW:"空闲显存不足",
  VRAM_UNKNOWN:"未能核实可用于放置的显存",
  GPU_FOOTPRINT:"旧计划受已用显存限制。使用 research-3.3 后请重新评估。",
  GPU_UTILIZATION:"观测利用率高于本次允许的上限",
  GPU_DRIVER_UNKNOWN:"驱动版本未知",
  GPU_LOAD_UNKNOWN:"显卡利用率未知",
  GPU_BUSY:"现场检查未通过。请核对 GPU 利用率和节点的 Runner 版本。",
  RUNNER_GPU_BUSY:"GPU 利用率未满足 Runner 的准入条件。",
  RUNNER_VRAM_LOW:"Runner 检查时空闲显存未满足申请要求。",
  SUBMIT_NOT_DELIVERED:"SSH 握手中断，控制端已核实提交未送达。未收到 Runner 拒绝回执。",
  REFUSAL_UNPROVEN:"无法核实提交时的 GPU 准入拒绝。请保留原始台账和传输记录。",
  ABSENCE_UNPROVEN:"无法核实提交未送达。请保留原始台账和传输记录。",
  GPU_CHANGED:"设备身份、分区模式、容量或驱动与计划不符。",
  GPU_BUDGET:"旧计划的 GPU 并发额度已满，请重新评估。",
  HOST_GPU_HELD:"旧计划受单机并发限制，请重新评估。",
  STORAGE_BUDGET:"本次申请会超出节点存储预算。请核对在途预留、留存占用和节点限额。",
  STORAGE_BUDGET_HISTORY:"节点存储预算记录与审计不符。请保留台账并核对。",
  LONG_JOB_BUDGET:"旧计划受试点长任务额度限制，请重新评估。",
  CANCEL_UNVERIFIED:"需要最新的运行身份核验，或已有取消请求。请先核对状态。",
  RECONCILE_FIRST:"原提交尚未核实。先核对原节点上的同一 Attempt。",
  ARTIFACT_UNAVAILABLE:"尚无封存证据，请先核对实验状态。",
  PRIVATE_INPUT:"配置包含受保护的名称或路径。请使用中性别名和已注册的资源。",
  INVALID_REQUEST:"输入未通过校验。请核对参数、文件选择及资源范围。",
  INVALID_V3:"项目配置不符合 v3 限制。请检查文件、模块名及资源范围。",
  INVALID_ARGUMENTS:"每一行只能填一个参数，不能包含空行或不可见字符。",
  INVALID_READ:"请选择一至三个允许同步的文件。",
  LOG_PAGE_CHANGED:"本机日志副本已更新，请读取台账并从最近一段重新浏览。",
  INVALID_LOG_PAGE:"只能浏览原实验的本机 stdout 或 stderr。",
  CURSOR_CORRUPT:"本机日志或结果分片校验失败。请保留原始台账和远端副本，先检查本机存储。",
  METRIC_UNAVAILABLE:"该结果尚未完整核验，或其中没有可识别的指标。",
  INVALID_COMPARISON:"请选择 2 到 4 个不同的实验。",
  DIFFERENT_PROJECT:"项目不同或配置受保护",
  DIFFERENT_TASK:"任务类型不同或声明不全",
  UNFINISHED_EVALUATION:"存在尚未成功完成的实验",
  SUMMARY_REQUIRED:"部分来源没有完整核验的汇总",
  DIFFERENT_REPORT:"结果文件或格式不同",
  REPORT_CONFLICT:"分类计数与报告存在冲突",
  REPORT_REQUIRES_TERMINAL:"生成报告需要每个实验都有已核实的终态回执。",
  REPORT_LIMIT:"报告超过本机大小限制。请减少实验数量。",
  INVALID_REPORT:"请选择 1 到 4 个不同的已结束实验。",
  REPORT_FILE_CHANGED:"原报告目录内有不同内容。已停止写入，请保留现有文件并核对存储。",
  REPORT_CHANGED:"报告内容或选择已变化。请重新读取台账并生成预览。",
  LOCAL_CHECK_FAILED:"本机证据核验未通过。请在总览执行本机自检，保留原始台账和归档。",
  CHOOSE_METRIC:"有多个可用的指标文件。请先在实验详情中选择一个来源。",
  START_UNVERIFIED:"进程已退出，未获得完整启动证据。请核对解释器、依赖、设备与标准错误。",
  OUTPUT_ERROR:"程序已结束，部分声明的输出不可用。请查看结果文件中的错误和截断标记。",
  NO_SCALARS:"没有可导出的标量。",
  NO_HISTORY:"没有已核验的历史样本。",
  AXIS_UNAVAILABLE:"未找到严格递增的非负整数步数或轮次。",
  EVENT_CONFLICT:"事件目录内有不同文件，已停止写入。请独立核对，勿直接覆盖。",
  SCALAR_UNDERFLOW:"存在会被单精度格式舍入到零的非零数值，请保留 CSV 原值。",
  SPLIT_UNALIGNED:"划分不同或未声明",
  SAMPLE_COUNT_UNALIGNED:"样本数不同或未声明",
  DIFFERENT_DATASET:"数据集引用不一致",
  METRIC_LIMIT:"文件超过 2 MiB，完整核验后请导出到本机查看。",
  METRIC_FORMAT:"没有识别出可展示的 JSON 或 CSV 指标。",
  INVALID_MATRIX:"分类计数须为 2 至 16 阶的非负整数方阵，已隐藏无法核对的矩阵。",
  MATRIX_SIZE_MISMATCH:"分类计数与报告样本数不符，已隐藏该矩阵。",
  ACCURACY_MISMATCH:"矩阵复算的准确率与报告值不一致，请核对单位和数据划分。",
  UAR_MISMATCH:"矩阵复算的平均召回率与报告值不一致，请核对类别方向和口径。",
  TEMPLATE_EXISTS:"这个模板名称已使用，请换一个名称或恢复归档中的模板。",
  TEMPLATE_ARCHIVED:"该模板已归档，请在项目页恢复后使用。",
  TEMPLATE_CHANGED:"模板版本已更改。请读取本机台账后重新选择。",
  REGISTRATION_CHANGED:"原申请、输入或既有关联已变化。请读取台账，如有需要用 CLI 重新登记。",
  CONFIG_STALE:"配置副本的原关联已变化。请用 config-copy 重新生成副本，核对差异后再登记。",
  REGISTRATION_EXPIRED:"申请已过期。核对文件后，在 CLI 重新使用 --stage。",
  UNKNOWN_TEMPLATE:"找不到这个模板，请在项目页重新选择。",
  INVALID_TEMPLATE_LABEL:"模板名支持 1 至 48 个汉字、字母、数字、下划线、短横线或内部空格。",
  INVALID_VARIANTS:"每行填一个值，需 2 至 6 个不同的非空参数，每个最多 512 个字符。",
  INVALID_POSITION:"请选择要替换的单个参数。",
  SOURCE_MISMATCH:"来源计划或原始快照与记录不符，请核对本机台账。",
  PROJECT_CHANGED:"项目或 Git 索引已变更。重新读取台账并核对文件。",
  BOOT_NODE_CHANGED:"原部署的系统身份校验未通过。请保留原记录，先核对启动身份、解释器和存储绑定。",
  DEPLOYMENT_DRIFT:"系统或存储身份与原部署不符。请先独立核对原节点与目录，保留原绑定。",
  BOOT_UNSAFE_STORAGE:"原部署的存储绑定未通过校验。请先核对原目录、权限和挂载。",
  FILE_NOT_REGISTERED:"所选文件已超出项目登记范围，请重新选择。",
  EMPTY_SELECTION:"请先选中至少一个文件。",
  IGNORED_OR_MISSING:"所选文件缺失或被 Git 忽略。请核对本机目录。",
  GIT_METADATA:"无法读取本机 Git 元数据，请检查仓库与 Git 状态。",
  SNAPSHOT_UNAVAILABLE:"无法验证原始快照。请核对本机存档或明确改选当前源码。",
  MANIFEST_UNAVAILABLE:"旧记录只有快照摘要，没有可核对的文件清单。",
  FROZEN_FILE_SCOPE:"冻结快照仅可使用原始文件集合，所有文件仍须在项目登记范围内。",
  MISSING_BINDING:"有配置项已失效。请重新选择或刷新对应节点后再预览。",
  FOLLOW_UNAVAILABLE:"只能跟踪刚刚核实仍在运行的实验。请先核对状态。",
  NOT_TERMINAL:"补齐文件需要完整的终态回执，请先核对原实验。",
  ALREADY_VERIFIED:"所选内容已完整校验。请选择尚未取回的文件。",
  SERIES_CLOSED:"本次连续读取已停止或凭据已使用，已核验进度仍保留。",
  SERIES_EXPIRED:"本次读取已到期，已核验进度仍保留。",
  SERIES_EARLY:"读取间隔过短，已停止本次跟踪。",
  UNKNOWN_RUN:"没有对应的实验记录。",
  UNKNOWN_RESEARCH_RUN:"没有对应的研究实验，请核对本机台账和 Run。",
  LEDGER_MISSING:"原账本不存在，请核对启动时指定的私有目录。",
  LEDGER_VERSION:"此应用不支持账本版本。请关闭工作台，用最近一次兼容的安装核对，不要改版本号。",
  LEDGER_SCHEMA:"账本结构或约束不兼容。请保留原文件，核对应用版本和控制根，不要重新初始化。",
  LEDGER_FORMAT:"账本文件格式不受支持。请检查原控制根，不要强制转换或清除事务文件。",
  LEDGER_SIDECAR:"本机存在事务文件。请等写入结束，若上次异常退出请保留现场核对。",
  CONTROLLER_CHANGED:"控制根身份已改变。请停止操作，关闭工作台并核对原安装绑定。",
  CONTROLLER_OWNER_CHANGED:"账本有不同操作者的记录，请核对本机账号和原控制根。",
  RESEARCH_LEDGER_MISSING:"这里没有研究工作台账本，请检查原控制端。",
  LEDGER_UNAVAILABLE:"本机账本暂时不可读，请核对占用和完整性。",
  LEDGER_CONFLICT:"账本记录或事件回放不一致。",
  PLAN_CORRUPT:"计划内容与保存的摘要不一致。",
  PLAN_HISTORY:"计划与原审计记录不一致，无法确认可用计划。",
  RESERVATION_HISTORY:"实验记录与预留历史不一致，无法确认现有作业占用。",
  STATE_HISTORY:"实验状态与原始发送、取消或后续更新记录不一致。",
  CLOSURE_HISTORY:"未提交计划的撤回或重评记录不一致，无法确认审批是否已关闭。",
  APPROVAL_RECORD:"找不到匹配的原始授权凭据。",
  RUNNER_REVIEW:"需要核对原部署。",
  RUNNER_ARCHIVE:"本机 Runner 存档缺失或证明不匹配。",
  RUNNER_UNCONFIRMED:"尚无原部署握手的确认记录。",
  DEPLOYMENT_CHANGED:"原部署记录或关联已变化。",
  DEPLOYMENT_MISSING:"缺少原部署记录。",
  PLACEMENT_MISMATCH:"原始放置与部署不匹配。",
  SEND_FENCE:"启动预检或发送记录不一致。",
  OUTPUT_CHANGED:"本机结果游标、片段或远端封存摘要不匹配。",
  ORPHAN_SEGMENTS:"本机存在缺少对应 Run 的结果片段。",
  LOCAL_IO:"本地读取或写入失败。请检查控制端私有目录。",
  LOCAL_ERROR:"无法完成操作，请重新读取台账，核对已有记录。",
  UNSAFE_PATH:"名称或路径不符合传输规则。",
  SENSITIVE_CONTENT:"文件命中敏感信息规则，已阻止传输。",
  SENSITIVE_ARGUMENT:"参数可能包含凭据，已阻止提交。",
  ENVIRONMENT_CHANGED:"环境与计划指纹不一致，已拒绝执行。",
  SOURCE_LIMIT:"所选源码超过 8 MiB。",
  MANIFEST_LIMIT:"文件清单超过 40,000 字节，请减少所选文件数量或缩短相对路径。",
  CONTRACT_LIMIT:"执行契约超过 49,152 字节，请减少所选文件或参数。",
  FILE_LIMIT:"所选单文件超出传输限制。",
  SHARE_CLOSED:"共享已撤销，未决定的请求已关闭。",
  SHARE_EXPIRED:"共享已到期，请先核对本机共享范围。",
  UNKNOWN_SHARE:"找不到这份共享，请重新读取本机记录。",
  SHARE_DIRECTORY_LIMIT:"共享历史目录过大，请通过受信终端核对。",
  AGENT_HISTORY:"共享操作的审计记录不一致，已停止。",
  NOT_VERIFIED:"仅可导出完整校验通过的内容。"
};
/** @param {string|null|undefined} code */
export function explain(code) { return code ? errors[code] || code : "—"; }

/** @param {string} code */
export function observationError(code) {
  if (code==="SSH_TIMEOUT") return "读取超时，请核对节点连接。";
  if (code==="APPROVAL_EXPIRED") return "本次确认已过期。需要时请重新核对范围。";
  return explain(code);
}

/** @param {string} key @param {string} value @param {string} selected */
export function option(key,value,selected) {
  return html`<option value="${key}" ${key===selected?"selected":""}>${value}</option>`;
}

/** @param {Dashboard} data @param {string} selected */
export function projectOptions(data,selected) {
  const groups=data.project_groups.filter(p=>p.runs>0);
  return html`${option("","全部项目",selected)}
    ${selected && !groups.some(g=>g.project_scope===selected) &&
      option(selected,"原登记待核对",selected)}
    ${groups.map(g=>option(g.project_scope,
      g.name+" · "+(g.current?"当前":"历史")+" "+short(g.project_scope,7)+" ("+g.runs+")",selected))}`;
}

/** @param {Dashboard} data @param {string|null} key */
export function registrationTag(data,key) {
  if (!key) return html`<span class="sub">登记待核对</span>`;
  const group=data.project_groups.find(g=>g.project_scope===key);
  if (group?.current) return null;
  return html`<span class="sub">${group?"历史登记":"登记待核对"} · ${short(key,7)}</span>`;
}

/** @param {string} label @param {unknown} value */
export function pairRow(label,value) {
  return html`<div><dt>${label}</dt><dd>${value}</dd></div>`;
}

/** @param {Heartbeat|null|undefined} sample */
function heartbeat(sample) {
  if (!sample) return "查看训练追踪";
  const p=sample.progress;
  const entry=Object.entries(sample.latest.metrics || {}).find(([k])=>k.endsWith("loss")) ||
    Object.entries(sample.latest.metrics || {})[0];
  const label=p?p.unit+" "+p.value+(p.total?" / "+p.total:""):"";
  const title=[label,entry && entry[0]+" "+metricLabel(entry[1])].filter(Boolean).join(" · ");
  return html`${title || "查看训练追踪"}<span class="sub">日志同步于 ${time(sample.synced_at)}</span>`;
}

/** @param {Dashboard} data @param {RunRow[]} rows @param {boolean} [compare]
 * @param {string[]} [selected] */
export function runTable(data,rows,compare=false,selected=[]) {
  if (!rows.length) return empty("暂无匹配的实验","可以从已注册的项目新建实验，或调整筛选条件。","flask");
  return html`<div class="table-wrap"><table class="runs-table">
    <thead><tr>${compare && html`<th>对比</th>`}<th>实验 / Run</th><th>执行状态</th>
    <th>原始放置</th><th>环境</th><th>已验证文件</th><th>创建时间</th><th>用时</th><th></th></tr></thead>
    <tbody>${rows.map(r => html`<tr>
      ${compare && html`<td><input type="checkbox" name="compare" value="${r.run}"
        aria-label="对比 ${short(r.run)}" ${selected.includes(r.run)?"checked":""}></td>`}
      <td><a class="run-link" href="#detail/${r.run}"><strong>${r.project}</strong>
        <code>${short(r.run,12)}</code></a>
        ${r.context && html`<div class="run-caption">
            ${(r.context.description || r.organization.note) && html`<span>${r.context.description || r.organization.note}</span>`}
            ${(r.context.dataset_label || r.context.datasets.length>0) && html`<span class="sub">数据 · ${r.context.dataset_label || r.context.datasets.join("、")}</span>`}
          </div>`}
          ${registrationTag(data,r.project_scope)}
        ${r.organization.archived && status("ARCHIVED")}
        ${r.organization.tags.length>0 && html`<span class="sub tag-text">${r.organization.tags.join(" · ")}</span>`}</td>
      <td data-name="执行状态">${runState(r)}${r.needs_check ?
          html`<span class="sub">上次 · ${r.execution}</span>` : ""}
            ${r.held && html`<a href="#detail/${r.run}/training" class="sub heartbeat">${heartbeat(r.heartbeat)}</a>`}</td>
      <td data-name="原始放置">${nodeName(data,r.placement.host)}
        <span class="sub mono">${r.placement.devices.map(gpuName).join(", ") || "CPU"}</span></td>
      <td data-name="环境">${r.environment || "系统 Python"}</td><td class="num" data-name="核验副本">
        ${localRefusal(r)?"无输出":html`<a class="text-link" href="#detail/${r.run}/outputs">${r.sync.verified} / ${r.sync.total}</a>`}
        ${r.sync.indexed>0 && html`<span class="sub">另 ${r.sync.indexed} 份索引</span>`}</td>
      <td data-name="创建时间">${time(r.created_at)}</td><td data-name="入口时长">${r.held?html`${elapsed(r.observed_seconds,false)}<span class="sub">提交至上次核对</span>`:elapsed(r.entry_seconds,r.clock_reversed)}</td>
      <td><a class="icon-link" href="#detail/${r.run}" aria-label="打开 ${short(r.run)}">${icon("right")}</a></td>
    </tr>`)}</tbody></table></div>`;
}
