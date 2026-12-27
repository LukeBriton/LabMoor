// Only a paired local operator can preflight files. Durable intake is a separate approval.
import {control,LocalError} from "./api.js";
import {button,byId,html,icon,link,mount,note,pairRow} from "./common.js";
import {open,notice} from "./dialogs.js";
import {approve,budget,CHUNK,digest,encode,errors,guidance,MAX_SIZE,names,send,splits} from "./measurements.js";
import * as tensor from "./eventpreview.js";

/** @typedef {import("./measurements.js").FileUI} FileUI */
/** @typedef {{id:string;until:number;wall:number;busy:boolean;
 * preview?:FilePreview;catalog?:EventCatalog;raw?:Uint8Array}} Session */
/** @type {Session|null} */
let active=null;
/** @type {SeriesBudget} */
let room;
let draining=false,timer=0,eventsEnabled=false;
const seconds=180;
const kinds={csv:"标准 CSV",jsonl:"标准 JSONL",trainer:"Trainer JSON",lightning:"Lightning CSV"};
const labels={...kinds,...tensor.kinds};
const sha=/^[a-f0-9]{64}$/;
/** @type {Record<string,string>} */
const problems={
  ...errors,
  ...tensor.problems,
  PREVIEW_CLOSED:"预检已到期或已释放。请核对原件后重新预检。",
  PREVIEW_CHANGED:"预览摘要、字节或接收位置不一致。已停止处理，请重新核对原件。",
  PREVIEW_LIMIT:"本机已有两份预检。请关闭不再需要的预检，或等 180 秒后再试。",
  PREVIEW_SIZE:"原件为空或超出所选类型的大小限制。",
  PREVIEW_RESTART:"请按递增顺序输入真实的重新计数位置，用英文逗号分隔。",
  LIGHTNING_LIMIT:"请检查 4 MiB、16,384 条数据、128 列、每行 16 KiB 和索引 8 MiB 的上限。",
  LIGHTNING_FORMAT:"需无 BOM 的 UTF-8 CSV。请核对引号、空行及换行，每条记录只占一行。",
  LIGHTNING_MAPPING:"请核对列号与目标。每行一条 N:split:metric。不可重复列或目标，不能选择 step 或 epoch。",
  LIGHTNING_FIELDS:"请核对唯一表头、step 列及每一行的字段数量。",
  LIGHTNING_CONFLICT:"同一步、同一拆分的指标或轮次存在不同值。不自动选择最后一条，请核对来源。",
  LIGHTNING_RESTART:"请按含表头的物理行号填写。前段与重启行必须有选中的测量值。",
  TRAINER_FORMAT:"请选择完整的 trainer_state.json，含对象数组 log_history。",
  TRAINER_DUPLICATE:"输入 JSON 含有重复字段，请核对原件。",
  TRAINER_FIELDS:"历史记录不可包含预设的 split 或 segment。",
  TRAINER_STEP:"请核对历史记录的整数 step。",
  TRAINER_NUMBER:"请核对数值、范围和单位。仅显式选择后可省略恰为零的学习率。",
  TRAINER_LIMIT:"请核对 4 MiB、16,384 条历史记录及 JSON 结构限制。",
  TRAINER_ORDER:"同一片段内步号和轮次不可回退。请核实是否发生过重新计数。",
  TRAINER_RESTART:"请按 log_history 记录号填写。前段与重启记录必须有可用测量值。",
  INVALID_REQUEST:"请核对文件类型、重新计数位置和列映射。",
  CONNECTION_LOST:"本机连接中断。暂存状态待核对，未自动重发。若暂存未释放，将在原期限到达后清除。"
};

/** @param {LocalHealth} service */
export const supported=service=>service.role==="operator" && service.features?.includes("metrics-preview-1")===true;

/** @param {LocalHealth} service */
export const events=service=>supported(service) && service.features?.includes("tensorboard-scalars-1")===true;

export async function read() {
  room=(await control("series-list",{limit:1})).budget;
}

/** @param {ControllerMode} mode @param {boolean} withEvents */
export function content(mode,withEvents) {
  draining=mode==="DRAINING";
  eventsEnabled=withEvents;
  return html`<div class="measure-intro preview-input">
    <section class="panel pad">
      <header class="spread"><h2>选择原件</h2><span class="micro">可选步骤 · 不占接收额度</span></header>
      <p>先在浏览器核对字节和摘要，同意后才发送到本机。预检与转换不登记文件，不创建实验。</p>
      <form id="preview-form" autocomplete="off">
        <div class="preview-fields">
          <label>文件类型<select name="kind" id="preview-kind">
            ${Object.entries(withEvents?labels:kinds).map(([key,value])=>html`<option value="${key}">${value}</option>`)}
          </select></label>
          <label>选择原件<span class="measure-picker">
            <span aria-hidden="true">选择文件</span><span id="preview-name" aria-live="polite">尚未选择文件</span>
            <input type="file" id="preview-source" name="source" aria-label="选择原件" accept=".csv" required>
          </span></label>
        </div>
        <p class="micro" id="preview-kind-guide">标准 CSV 必须有 step、split，不使用引号。最多 1 MiB。</p>
        ${withEvents && html`<div id="event-privacy" hidden>
          ${note("查看标签目录和转换都需要发送整个二进制原件。文件可能含图、路径、主机信息或私有标签。只选择已停止写入且允许本机服务处理的单个文件。","warn")}
          <p class="micro">如果原件不应送到本机服务，可用离线命令 <code>controller tensorboard-convert</code>
            转换后只导入标准 JSONL。</p></div>`}
        <fieldset id="preview-options" disabled hidden>
          <div id="preview-columns" hidden>
            <label>列映射<textarea name="mappings" rows="4" maxlength="4096" spellcheck="false"
              aria-describedby="preview-map-hint" placeholder="3:train:loss&#10;5:val:accuracy"></textarea></label>
            <p class="micro" id="preview-map-hint">留空使用默认映射。填写后完全替换默认映射，每行一个 N:split:metric。
              列号从 1 起，拆分为 train、val 或 test。指标可选 loss、accuracy、f1、uar、lr、elapsed_s 或 samples。</p>
            <details><summary>默认如何识别列？</summary>
              <p class="micro">拆分和指标用下划线或斜线连接，例如 train_loss、val/acc。acc 表示 accuracy，
                单列 lr 映射到 train。带 _step、_epoch 后缀的列需自行选择。比例须为 0–1。</p>
            </details>
          </div>
          ${withEvents && tensor.controls()}
          <label>重新计数位置<input name="starts" maxlength="256" placeholder="可选，例如 51,102" aria-describedby="preview-start-hint"></label>
          <p class="micro" id="preview-start-hint"></p>
          <label class="check"><input type="checkbox" name="omit">省略恰为零的学习率</label>
        </fieldset>
        <div class="actions"><button class="btn primary" type="submit">${icon("search")}核对原件</button>
          <span class="micro">预检有效期最多 180 秒 · 更改选项或离开此页会清除结果</span></div>
      </form>
      <div id="preview-standard">${guidance()}</div>
    </section>
    <div>${budget(room)}
      <p class="micro">只选有权在本机处理的文件。转换后请另存原件、JSONL 与来源索引。
        回到${link("measurements","指标文件")}可直接接收标准文件或继续原记录。</p>
    </div>
  </div>
  <div id="preview-progress"></div>
  <div id="preview-result" tabindex="-1"></div>`;
}

/** @param {EventTarget|null} field */
export function edit(field) {
  if (!(field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement ||
        field instanceof HTMLSelectElement)) return;
  if (field.form?.id==="event-map") {
    byId("event-map-status").textContent="";
    return;
  }
  if (field.form?.id!=="preview-form") return;
  clear();
  const kind=byId("preview-kind"),source=byId("preview-source"),options=byId("preview-options");
  if (!(kind instanceof HTMLSelectElement && source instanceof HTMLInputElement && options instanceof HTMLFieldSetElement)) return;
  const wide=kind.value==="lightning",trainer=kind.value==="trainer";
  const event=eventsEnabled && tensor.isEvent(kind.value),convert=event && kind.value==="tensorboard";
  options.disabled=options.hidden=!(wide || trainer || convert);
  byId("preview-standard").hidden=event || !options.hidden;
  byId("preview-columns").hidden=!wide;
  if (eventsEnabled) {
    byId("event-options").hidden=!convert;
    byId("event-privacy").hidden=!event;
    const wasEvent=kind.dataset.event==="yes";
    if (wasEvent && !event) source.value="";
    if (field===kind && (event || wasEvent) || event && field===source) tensor.reset(field.form,field===source);
    kind.dataset.event=event?"yes":"no";
  }
  source.accept=event?"":trainer?".json":kind.value==="jsonl"?".jsonl":".csv";
  const chosen=source.files?.[0];
  if (event) source.title=chosen?"已选择事件文件":"选择单个事件文件";
  else source.removeAttribute("title");
  byId("preview-name").textContent=chosen?(event?"已选择事件文件":chosen.name)+" · "+chosen.size+" B":"尚未选择文件";
  byId("preview-kind-guide").textContent=event?(convert?
    "转换标量 · 仅限未压缩事件文件，最多 4 MiB。不追尾、不合并文件。":
    "只列标签目录 · 最多 4 MiB。按帧核对标量标签，非内置名称仅显示摘要。不会转换或导入。"):wide?
    "Lightning CSV · 最多 4 MiB。必填 step。同一步可合并互补或等值指标，不补缺失。":
    trainer?"Trainer JSON · 最多 4 MiB。从 log_history 提取 loss、learning_rate 和 eval_loss、eval_accuracy、eval_f1、eval_uar。":
    kind.value==="csv"?"标准 CSV 必须有 step、split，不使用引号。最多 1 MiB。":
    "标准 JSONL 每行一个对象，必填 step、split。最多 1 MiB。";
  byId("preview-start-hint").textContent=(convert?"按 TFRecord 帧号，文件头是第 1 帧。新片段须从已映射的标量帧开始。":
    wide?"按原 CSV 物理行号，表头是第 1 行。":"按 log_history 记录号，从 1 开始，包含未输出的记录。")+
    "只填真实的重启位置，按递增顺序用英文逗号分隔。";
}

/** @param {unknown} condition @param {string} [code] */
function check(condition,code="PREVIEW_CHANGED") {
  if (!condition) throw new LocalError(code);
}

/** @param {FormData} fields @param {PreviewKind} kind */
function choices(fields,kind) {
  const wide=kind==="lightning",event=kind==="tensorboard",convert=wide || event || kind==="trainer";
  const text=convert?String(fields.get("starts") || "").trim():"";
  const parts=text?text.split(",").map(n=>n.trim()):[];
  const restart_at=parts.map(Number);
  check(parts.length<32 && parts.every((s,i)=>/^[1-9][0-9]{0,4}$/.test(s) &&
    restart_at[i]>(i?restart_at[i-1]:wide?2:1) && restart_at[i]<=(wide?16385:16384)),"PREVIEW_RESTART");
  const custom=wide || event?String(fields.get(event?"tags":"mappings") || "").trim():"";
  const mappings=custom?custom.split(/\r?\n/).map(s=>s.trim()):null;
  if (mappings) check(mappings.length<=128 && mappings.every(s=>
    /^[1-9][0-9]{0,2}:(train|val|test):(loss|accuracy|f1|uar|lr|elapsed_s|samples|epoch)$/.test(s) &&
      (event || !s.endsWith(":epoch")) && Number(s.split(":")[0])<=128),event?"TENSORBOARD_MAPPING":"LIGHTNING_MAPPING");
  return {kind,restart_at,mappings,omit_zero_lr:convert && fields.has("omit")};
}

/** @param {PreviewInput} input */
function review(input) {
  const event=tensor.isEvent(input.kind);
  const convert=input.kind==="trainer" || input.kind==="lightning" || input.kind==="tensorboard";
  return open("确认发送到本机预检",html`
    <dl class="facts" data-preview-review>
      ${pairRow("原件",labels[input.kind]+" · "+input.size+" B")}
      ${convert && pairRow(event?"重启帧号":input.kind==="trainer"?"重启记录号":"重启物理行号",input.restart_at.join(", ") || "无")}
      ${convert && pairRow("零学习率",input.omit_zero_lr?"明确省略":"遇到零值拒绝")}
      ${input.kind==="lightning" && pairRow("列映射",input.mappings?.join(" · ") || "默认识别")}
      ${input.kind==="tensorboard" && pairRow("标签映射",input.mappings?.join(" · ") || "默认识别")}
      ${input.kind==="event-catalog" && pairRow("处理范围","只列标量标签目录，不转换或导入")}
    </dl>
    <p>原件 SHA-256</p><pre class="code-block measure-sha">${input.sha256}</pre>
    ${note((event?"将发送整个二进制原件，可能含图、主机信息、路径和私有标签。":
      "将发送原件全部字节，包括未选择的列、备注和路径等内容。")+
      "请先排除凭据和无权处理的信息。文件名与本机路径不会另行发送。","warn")}
    <p>本机服务只在内存中处理，最长 180 秒。不登记文件、不计入接收额度或备份。持久接收仍需另行确认。</p>`,
    "发送并预检","primary","我已核对原件和选项，允许本机服务处理完整内容");
}

/** @param {number} n @param {number} [max] */
const positive=(n,max=Number.MAX_SAFE_INTEGER)=>Number.isSafeInteger(n) && n>0 && n<=max;

/** @param {PreviewResponse} result @param {PreviewInput} input @param {HTMLFormElement} form */
async function validate(result,input,form) {
  const {digest:reviewed,...body}=result;
  const {source}=result;
  check(source.size===input.size && source.sha256===input.sha256 && positive(source.records,16384));
  check(sha.test(reviewed));
  // The preview contains only ASCII names and safe integer counts. Rebuild its sorted receipt.
  const canonical=JSON.stringify(body,(_,v)=>v && typeof v==="object" && !Array.isArray(v)?
    Object.fromEntries(Object.keys(v).sort().map(key=>[key,v[key]])):v);
  check(await digest(new TextEncoder().encode(canonical))===reviewed);
  if (result.format==="tensorboard-catalog-1") {
    check(input.kind==="event-catalog");
    await tensor.validateCatalog(result);
    return;
  }
  const {groups}=result;
  check(Array.isArray(groups) && positive(groups.length,32));
  let total=0;
  const keys=new Set();
  for (const group of groups) {
    const key=group.segment+"-"+group.split;
    check(Number.isInteger(group.segment) && group.segment>=0 && group.segment<=63 &&
      Object.hasOwn(splits,group.split) && !keys.has(key) && positive(group.rows,8192));
    keys.add(key);
    const entries=Object.entries(group.counts);
    check(entries.length && entries.every(([metric,n])=>Object.hasOwn(names,metric) && positive(n,group.rows)));
    total+=group.rows;
  }
  check(total<=8192);
  if (result.format==="series-input-1") {
    check(result.source.type===input.kind && result.source.records===total);
    return;
  }
  check(result.output.file==="measurements.jsonl" && positive(result.output.size,MAX_SIZE) &&
    result.output.rows===total && sha.test(result.output.sha256) && result.provenance.file==="provenance.json" &&
    positive(result.provenance.size,8*MAX_SIZE) && sha.test(result.provenance.sha256));
  check(JSON.stringify(result.restart_at)===JSON.stringify(input.restart_at) &&
    (result.mapping.omit_zero_lr ?? false)===input.omit_zero_lr &&
    Object.values(result.ignored).every(v=>Number.isSafeInteger(v) && v>=0));
  if (result.format==="trainer-history-1") {
    check(input.kind==="trainer" && result.mapping.step==="integer" && result.mapping.epoch==="integral_only");
    return;
  }
  if (result.format==="tensorboard-scalars-1") {
    check(input.kind==="tensorboard");
    tensor.validateMapping(result,input,form);
    return;
  }
  const {mapping,source:wide}=result;
  check(result.format==="lightning-csv-1" && input.kind==="lightning" && positive(wide.columns,128) &&
    positive(mapping.step,wide.columns) && (mapping.epoch===null || positive(mapping.epoch,wide.columns)) &&
    positive(mapping.columns.length,wide.columns));
  const mapped=mapping.columns.map(c=>{
    check(positive(c.column,wide.columns) && Object.hasOwn(splits,c.split) && Object.hasOwn(names,c.metric));
    return [c.column,c.split,c.metric].join(":");
  });
  if (input.mappings) check(mapped.sort().join()===input.mappings.slice().sort().join());
}

/** @param {string} label @param {string} value */
function fingerprint(label,value) {
  return html`<div class="preview-hash">
    <div class="spread"><span>${label}</span>${button("copy","复制","copy","small subtle",value,false,"复制"+label)}</div>
    <code>${value}</code></div>`;
}

/** @param {FilePreview} result */
function mapping(result) {
  if (result.format==="series-input-1") return html`<p>原始 step 按片段和拆分分别严格递增，缺步不填补。</p>`;
  if (result.format==="tensorboard-scalars-1") return tensor.mapping(result);
  const ignored=result.ignored;
  return html`<dl class="facts">
    ${pairRow(result.format==="lightning-csv-1"?"重启物理行号":"重启记录号",result.restart_at.join(", ") || "无")}
    ${pairRow("零学习率",result.mapping.omit_zero_lr?"已省略 "+ignored.zero_lr+" 项":"未启用省略")}
    ${result.format==="lightning-csv-1"?html`
      ${pairRow("计数来源","step 第 "+result.mapping.step+" 列 · "+(result.mapping.epoch?"epoch 第 "+result.mapping.epoch+" 列":"无 epoch"))}
      ${pairRow("指标列映射",result.mapping.columns.map(c=>[c.column,c.split,c.metric].join(":")).join(" · "))}
      ${pairRow("合并与去重","额外贡献 "+result.merged+" 行次 · 等值重复 "+result.duplicates+" 项")}
      ${pairRow("未选中",result.ignored.columns+" 列 · "+result.ignored.cells+" 个单元格")}
    `:html`
      ${pairRow("计数来源","step 整数 · epoch 仅保留整数轮次")}
      ${pairRow("训练 / train","loss → loss · learning_rate → lr")}
      ${pairRow("验证 / val","eval_loss、eval_accuracy、eval_f1、eval_uar")}
      ${pairRow("未映射字段","顶层 "+result.ignored.top_level_fields+" · 历史 "+result.ignored.fields)}
      ${pairRow("其他忽略项","非整数轮次 "+result.ignored.fractional_epochs+" · 空值 "+result.ignored.null_values)}
    `}
    ${pairRow("未输出记录",ignored.records+" 条")}
  </dl><p class="micro">各项统计可能重叠。请自行核对训练来源、单位与拆分，比例按 0–1 解释。</p>`;
}

/** @param {FilePreview} result */
function coverage(result) {
  return html`<section class="panel pad preview-coverage">
    <h2>分组与有效计数</h2><p class="micro">分别按片段与拆分统计。缺项不计入有效数。</p>
    <ul>${result.groups.map(g=>html`<li><div class="spread">
        <strong>片段 ${g.segment} · ${splits[g.split]} ${g.split}</strong><span>${g.rows} 行</span></div>
        <div class="inline">${Object.entries(g.counts).map(([k,n])=>html`
          <span>${names[/** @type {SeriesMetric} */(k)]} <b>${n}</b></span>`)}</div>
      </li>`)}</ul>
  </section>`;
}

/** @param {FilePreview} result */
function receipt(result) {
  const standard=result.format==="series-input-1";
  const bytes=standard?result.source.size:result.output.size;
  const full=room.count>=room.max_count || room.available<bytes;
  return html`<section class="preview-grid">
    <article class="panel pad">
      <h2>${standard?"标准文件预检通过":"转换结果待核对"}</h2>
      <p>${standard?kinds[result.source.type]:result.format==="trainer-history-1"?"Trainer JSON":
        result.format==="tensorboard-scalars-1"?"TensorBoard · "+result.source.tags+" 个标签":"Lightning CSV · "+result.source.columns+" 列"}
        · ${result.source.records} ${result.format==="tensorboard-scalars-1"?"帧":"条记录"} · ${result.source.size} B</p>
      ${fingerprint("原件 SHA-256",result.source.sha256)}
      ${fingerprint("预检摘要",result.digest)}
      ${mapping(result)}
    </article>
    ${coverage(result)}
  </section>
  ${!standard && html`<section class="panel pad preview-artifacts">
    <h2>另存转换文件</h2>
    <p>两份文件分别核对长度和 SHA-256 后下载。请保存到全新私有目录并核对原名，浏览器可能自动加序号。
      可用 CLI 复算核对。来源索引将 JSONL 行关联到原件，原件请另外保管。</p>
    <div class="preview-grid">
      ${[result.output,result.provenance].map((file,i)=>html`<div>
        ${fingerprint(file.file+" · SHA-256",file.sha256)}
        <div class="spread"><span class="micro">${i===0?result.output.rows+" 行 · ":""}${file.size} B</span>
          ${button(i===0?"preview-output":"preview-provenance",i===0?"下载 JSONL":"下载来源索引","down","small")}</div>
      </div>`)}
    </div>
  </section>`}
  <section class="panel pad preview-intake">
    <h2>单独批准导入</h2>
    <p>${standard?"接收预检过的原始文件。":"只接收转换后的 JSONL。原日志和来源索引不进入台账。中断续传需重选同一份 JSONL，请先下载。"}
      登记将占用 1 份记录并预留 ${bytes} B，当前可用 ${room.available} B。</p>
    ${draining && note("正在排空，暂不接收新文件。","warn")}
    ${full && note(errors.FILE_BUDGET,"warn")}
    <form id="preview-import">
      <label>本机标签<input name="label" required maxlength="48" placeholder="例如 验证集复测" autocomplete="off" ${draining||full?"disabled":""}></label>
      <button type="submit" class="btn primary" ${draining||full?"disabled":""}>${icon("check")}核对导入</button>
    </form>
  </section>`;
}

/** @param {string} id */
async function drop(id) {
  const reply=await control("file-preview-drop",{id});
  check(reply.closed===true);
}

export function clear(release=true) {
  const current=active;
  active=null;
  clearInterval(timer);
  const dialog=document.querySelector("dialog[open]:has([data-preview-review])");
  if (dialog instanceof HTMLDialogElement) dialog.close("close");
  document.getElementById("preview-progress")?.replaceChildren();
  document.getElementById("preview-result")?.replaceChildren();
  if (release && current?.id) void drop(current.id).catch(()=>{}); // Original TTL still applies.
}

export function close() {
  clear();
  const form=document.getElementById("preview-form");
  if (form instanceof HTMLFormElement) {
    form.reset();
    edit(byId("preview-kind"));
    byId("preview-kind").focus();
  }
  notice("已清除本页预检。若本机暂存未能释放，将按原期限到期。");
}

export function interrupt() {
  if (active?.busy) {
    clear();
    mount(byId("preview-progress"),note("页面已离开前台，预检或提取已中止。没有自动接收文件。","warn"));
  }
}

/** @param {Session} s */
function remaining(s) {
  return Math.ceil(Math.min(s.until-performance.now(),s.wall-Date.now())/1000);
}

/** @param {Session} s */
function checkCurrent(s) {
  check(active===s && location.hash==="#filepreview" && !document.hidden &&
    (!s.until || remaining(s)>0),"PREVIEW_CLOSED");
}

/** @param {Session} s @param {unknown} error */
function failed(s,error) {
  if (active!==s) return;
  const code=error instanceof LocalError?error.code:"PREVIEW_CHANGED";
  if (["BROWSER_CHANGED","BROWSER_STORAGE","SESSION_REQUIRED","CONTROLLER_CHANGED"].includes(code)) {
    clear(false);
    throw error;
  }
  clear(code!=="PREVIEW_CLOSED" && code!=="CONNECTION_LOST");
  const where=byId("preview-result");
  mount(where,html`<div role="alert">
    ${note((problems[code] || "预检或提取失败，请重新核对本机状态和原件。")+" · "+code,"bad")}
    <p class="micro">本次预检未登记文件或占用接收额度。</p>
  </div>`);
  where.focus();
}

/** @param {Session} s */
function tick(s) {
  if (active!==s) return;
  const left=remaining(s);
  if (left<=0) {
    failed(s,new LocalError("PREVIEW_CLOSED"));
    return;
  }
  byId("preview-time").textContent="剩余 "+left+" 秒";
}

/** @param {string} text @param {number} [done] @param {number} [max] */
function progress(text,done=0,max=0) {
  const target=byId("preview-progress");
  if (!target.firstChild) mount(target,html`<div class="panel spread">
      <div class="inline"><strong id="preview-step" role="status"></strong><span id="preview-time" role="timer"></span></div>
      ${button("preview-close","关闭预检","close","small")}
      <div id="preview-bytes" class="local-progress"></div></div>`);
  if (byId("preview-step").textContent!==text) byId("preview-step").textContent=text;
  byId("preview-bytes").hidden=!max;
  if (max) mount(byId("preview-bytes"),html`<progress aria-label="${text}" max="${max}" value="${done}"></progress>
    <span class="micro">${done} / ${max} B</span>`);
}

/** @param {Session} s */
async function pace(s) {
  await new Promise(resolve=>window.setTimeout(resolve,16));
  checkCurrent(s);
}

/** @param {HTMLFormElement} form @param {Session} s */
async function start(form,s) {
  const fields=new FormData(form);
  const file=fields.get("source"),kind=fields.get("kind");
  if (!(file instanceof File) || (kind!=="trainer" && kind!=="lightning" && kind!=="csv" && kind!=="jsonl" &&
      (!eventsEnabled || kind!=="event-catalog" && kind!=="tensorboard")))
    throw new LocalError("FILE_READ");
  const standard=kind==="csv" || kind==="jsonl";
  check(positive(file.size,standard?MAX_SIZE:MAX_SIZE*4),"PREVIEW_SIZE");
  const options=choices(fields,kind);
  let data;
  try { data=new Uint8Array(await file.arrayBuffer()); }
  catch { throw new LocalError("FILE_READ"); }
  check(file.size===data.length,"FILE_READ");
  const input={...options,size:data.length,sha256:await digest(data)};
  checkCurrent(s);
  if (kind==="tensorboard") tensor.verifySource(form,input.sha256);
  if (!await review(input)) {
    if (active===s) clear();
    return;
  }
  checkCurrent(s);
  s.wall=Date.now()+seconds*1000;
  s.until=performance.now()+seconds*1000;
  progress("准备本机预检",0,data.length);
  byId("preview-progress").scrollIntoView({block:"nearest"});
  tick(s);
  timer=window.setInterval(()=>tick(s),1000);
  const handle=await control("file-preview-start",input);
  check(/^[a-f0-9]{32}$/.test(handle.id));
  if (active!==s) {
    await drop(handle.id).catch(()=>{});
    return;
  }
  s.id=handle.id;
  check(handle.seconds===seconds && handle.chunk===CHUNK);
  for (let offset=0;offset<data.length;offset+=CHUNK) {
    await pace(s);
    const end=Math.min(offset+CHUNK,data.length);
    const reply=await control("file-preview-append",{id:s.id,offset,data:encode(data.subarray(offset,end))});
    checkCurrent(s);
    check(reply.received===end);
    progress("发送原件",end,data.length);
    if (end!==data.length) check(reply.preview===null);
    else {
      if (standard || kind==="event-catalog") s.id="";
      if (!reply.preview) throw new LocalError("PREVIEW_CHANGED");
      await validate(reply.preview,input,form);
      checkCurrent(s);
      s.busy=false;
      const where=byId("preview-result");
      if (reply.preview.format==="tensorboard-catalog-1") {
        s.catalog=reply.preview;
        progress("已读取目录 · 未转换");
        mount(where,tensor.catalog(reply.preview,fingerprint));
      } else {
        s.preview=reply.preview;
        if (standard) s.raw=data;
        progress(standard?"已预检 · 尚未登记":"已转换 · 尚未登记");
        mount(where,receipt(reply.preview));
      }
      where.focus({preventScroll:true});
      byId("preview-progress").scrollIntoView({block:"start"});
    }
  }
}

/** @param {Session} s @param {FilePreview} result @param {PreviewPart} part */
async function extract(s,result,part) {
  checkCurrent(s);
  if (result.format==="series-input-1") {
    if (!s.raw || part!=="output") throw new LocalError("PREVIEW_CHANGED");
    check(s.raw.length===result.source.size && await digest(s.raw)===result.source.sha256);
    checkCurrent(s);
    return s.raw;
  }
  const {size,sha256}=result[part];
  const data=new Uint8Array(size);
  for (let offset=0;offset<size;offset+=CHUNK) {
    progress(part==="output"?"核对 JSONL":"核对来源索引",offset,size);
    await pace(s);
    const reply=await control("file-preview-read",{id:s.id,digest:result.digest,part,offset});
    checkCurrent(s);
    const block=Uint8Array.from(atob(reply.data),char=>char.charCodeAt(0));
    const end=Math.min(offset+CHUNK,size);
    check(reply.part===part && reply.offset===offset && block.length===end-offset &&
      encode(block)===reply.data && reply.next===(end===size?null:end));
    data.set(block,offset);
  }
  check(await digest(data)===sha256);
  checkCurrent(s);
  progress("转换文件已核对 · 尚未登记");
  return data;
}

/** @param {string} action @param {FileUI} ui */
export async function act(action,ui) {
  if (action==="preview-close") return close();
  const s=active;
  if (eventsEnabled && (action==="preview-catalog" || action==="preview-tags" || action==="preview-default")) {
    const kind=byId("preview-kind");
    if (!(kind instanceof HTMLSelectElement) || location.hash!=="#filepreview" || document.hidden || s?.busy) return;
    if (action==="preview-catalog" && kind.value==="tensorboard") {
      kind.value="event-catalog";
      edit(kind);
      kind.focus();
      return;
    }
    if (!s?.catalog || !s.catalog.tags.length || kind.value!=="event-catalog") return;
    if (remaining(s)<=0) return failed(s,new LocalError("PREVIEW_CLOSED"));
    const mapping=tensor.selected(s.catalog,action==="preview-tags");
    if (!mapping) return;
    kind.value="tensorboard";
    edit(kind);
    tensor.apply(s.catalog,mapping);
    return;
  }
  if (!s?.preview || s.busy || s.preview.format==="series-input-1" ||
      (action!=="preview-output" && action!=="preview-provenance")) return;
  const part=action==="preview-output"?"output":"provenance";
  s.busy=true;
  try {
    const data=await extract(s,s.preview,part);
    checkCurrent(s);
    ui.save(s.preview[part].file,new Blob([Uint8Array.from(data)],{type:"application/octet-stream"}));
    notice("下载已请求，请核对保存位置、文件名和 SHA-256。");
  } catch (error) {failed(s,error);}
  finally {s.busy=false;}
}

/** @param {HTMLFormElement} form @param {FileUI} ui */
export async function submit(form,ui) {
  if (form.id==="preview-form") {
    clear();
    const s=active={id:"",until:0,wall:0,busy:true};
    try {await start(form,s);}
    catch (error) {failed(s,error);}
    return;
  }
  const s=active;
  if (form.id!=="preview-import" || !s?.preview || s.busy || draining) return;
  const result=s.preview;
  const field=form.elements.namedItem("label");
  if (!(field instanceof HTMLInputElement)) return;
  const label=field.value.trim();
  if (!label) {
    field.focus();
    notice("请填写不含隐私的本机标签。");
    return;
  }
  const standard=result.format==="series-input-1";
  const file=standard?result.source:result.output;
  let approval;
  s.busy=true;
  try {
    check(room.count<room.max_count && room.available>=file.size,"FILE_BUDGET");
    const data=await extract(s,result,"output");
    checkCurrent(s);
    if (field.value.trim()!==label) {
      notice("标签已变化，请重新核对导入。");
      field.focus();
      return;
    }
    field.readOnly=true;
    approval=await approve(form,{label,format:standard?result.source.type:"jsonl",size:file.size,sha256:file.sha256},
      data,null,new Date(s.wall).toISOString(),!standard);
    checkCurrent(s);
    if (!approval) return;
    if (s.id) {
      const id=s.id;
      s.id="";
      await drop(id);
      checkCurrent(s);
    }
  } catch (error) {
    failed(s,error);
    return;
  } finally {
    field.readOnly=false;
    s.busy=false;
  }
  // All persistent decisions, reconciliation, pausing and continuation use the original intake path.
  clear();
  await send(approval,ui);
}
