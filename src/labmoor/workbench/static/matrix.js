import {call,LocalError} from "./api.js";
import {button,byId,bytes,explain,hash,html,link,mib,mount,note,option,pairRow,runtimeLimit,short,status} from "./common.js";
import {open} from "./dialogs.js";
import * as hints from "./arguments.js";

const sha=/^[a-f0-9]{64}$/;
const uuid=/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
/** @type {Plan|null} */
let source=null;
/** @type {ResearchMatrix|null} */
let batch=null;
/** @type {MatrixSpec|null} */
let reviewed=null;
let issue="", recent="";

/** @param {string} key */
export function focus(key) {
  return key.startsWith("from-") && uuid.test(key.slice(5))?key.slice(5):undefined;
}

/** @param {Dashboard} index @param {string} id */
function find(index,id) {
  return index.plans.find(p=>p.id===id) || (index.focused_plan?.id===id?index.focused_plan:null);
}

/** @param {string} code */
function message(code) {
  /** @type {Record<string,string>} */
  const advice={
    INVALID_MATRIX:"请选择不同的两个值位置。核对原值和每行新值，两个轴各需 2 至 4 个不同的值。数值换种写法也算重复。",
    MATRIX_DRAFT_REQUIRED:"基线须为设置可见、尚未使用的离线草稿。原草稿可能已移出或已重新评估。",
    UNKNOWN_MATRIX:"当前台账未找到该矩阵。请核对摘要和控制端。若保存回执丢失，请稍后再查询，不要重复保存。",
    MATRIX_PENDING:"保存请求已发出。正在等待本机回执，请勿重复操作。",
    MATRIX_UNCERTAIN:"未能核对操作回执。请按下方摘要回查原记录，确认结果前不要重复操作。",
    MATRIX_MEMBER:"当前计划可能已过期、移出、重评或提交。请先重新读取矩阵，过期计划可在全部草稿中按标识核对。",
    MATRIX_KEY:"请输入矩阵的完整 SHA-256 摘要，共 64 位小写十六进制字符。",
    REVIEW_REQUIRED:"原草稿或核对条件已变化。请重新读取台账，再核对冻结草稿。"
  };
  return advice[code] || explain(code);
}

/** @param {string} code */
function problem(code) {
  return html`<div role="alert">${note(message(code),"warn")}<code>${code}</code></div>`;
}

/** @param {unknown} error */
function errorCode(error) {
  const code=error instanceof LocalError?error.code:"LOCAL_ERROR";
  if (["SESSION_REQUIRED","PAIRING_DENIED","PAIRING_EXPIRED","BROWSER_CHANGED","BROWSER_STORAGE",
    "PLAN_CORRUPT","PLAN_HISTORY","RESERVATION_HISTORY","STATE_HISTORY","CLOSURE_HISTORY","LEDGER_CONFLICT"].includes(code))
    throw error;
  return code;
}

/** @param {ResearchMatrix} result @param {string|null} id */
function check(result,id) {
  if (!result || result.saved!==(id!==null) || !sha.test(result.id) || id && result.id!==id ||
      !uuid.test(result.parent) || !sha.test(result.confirm) || !sha.test(result.snapshot) ||
      !result.settings || !Array.isArray(result.settings.argv) || !Array.isArray(result.values) ||
      !Array.isArray(result.units) || !Array.isArray(result.rows) || result.rows.length!==result.count ||
      result.count!==result.units.length*result.values.length || !["seed","fold"].includes(result.axis) ||
      !result.rows.every((r,i)=>r?.index===i+1 && uuid.test(r.draft) && sha.test(r.input) &&
        Array.isArray(r.argv) && r.argv[result.position-1]===r.value && r.argv[result.unit_position-1]===r.unit &&
        (id===null?r.phase==="PREVIEW" && r.current===null && r.confirm===null && r.run===null && r.attempt===null:
          r.current && uuid.test(r.current) && r.confirm && sha.test(r.confirm) &&
          (r.run===null?r.attempt===null:r.attempt && uuid.test(r.run) && uuid.test(r.attempt)))))
    throw new LocalError("MATRIX_HISTORY");
  return result;
}

/** @param {string} key @param {Dashboard} index */
export async function read(key,index) {
  source=batch=reviewed=null;
  issue="";
  if (!key) return;
  const id=focus(key);
  if (id) {
    const base=find(index,id);
    if (base?.settings && base.local_source) source=base;
    else issue="MATRIX_DRAFT_REQUIRED";
  } else if (sha.test(key)) {
    try {
      batch=check(await call("matrix-view",{matrix:key}),key);
      recent=key;
    } catch (err) { issue=errorCode(err); }
  } else issue="MATRIX_KEY";
}

/** @param {string} key */
function search(key) {
  return html`<section class="panel pad spread">
    <div><h2>回查已保存矩阵</h2>
      <p class="micro">粘贴保存时的矩阵摘要，或从原始成员进入。</p>
      ${recent && recent!==key && link("matrix/"+recent,"最近核对 · "+short(recent),"list")}</div>
    <form id="matrix-search" class="actions" autocomplete="off">
      <input required aria-label="矩阵摘要" type="text" pattern="[0-9a-f]{64}" spellcheck="false"
        title="完整的 64 位小写十六进制摘要" placeholder="矩阵摘要 · SHA-256" value="${sha.test(key)?key:""}">
      <button class="btn" type="submit">回查矩阵</button>
    </form>
  </section>`;
}

/** @param {Settings} s @param {string} parent @param {string} snapshot */
function baseline(s,parent,snapshot) {
  return html`<section class="panel pad matrix-base">
    <div class="spread"><h2>${s.project} · ${s.group}</h2>
      <div class="inline micro">基线 ${hash(parent)} 快照 ${hash(snapshot)}
        ${button("plan-files","核对文件","list","small",parent)}</div>
    </div>
    <div class="inline"><code>${s.entry}</code><span>${s.environment || "默认环境"}</span>
      <span>每项 ${resources(s)}</span><strong>时限 ${runtimeLimit(s.seconds)}</strong></div>
    <details><summary>冻结配置与原参数 · ${s.argv.length} 个位置</summary>
      <ol class="matrix-argv">${s.argv.map(arg=>html`<li><code>${JSON.stringify(arg)}</code></li>`)}</ol>
      <dl class="facts">
        ${pairRow("资源引用",s.references.map(r=>r.name).join("、") || "无")}
        ${pairRow("日志 / 产物上限",bytes(s.log_bytes)+" / "+bytes(s.artifact_bytes))}
        ${pairRow("输出",s.outputs.join("、") || "无")}
        ${pairRow("检查点",s.checkpoints.join("、") || "无")}
        ${pairRow("冻结快照",snapshot)}
      </dl></details>
  </section>`;
}

/** @param {Settings} s */
function resources(s) {
  return s.cpu+" 核 · "+mib(s.memory_mib)+" · "+(s.gpu_count?s.gpu_count+" × GPU，单卡 ≥ "+mib(s.min_free_mib):"CPU");
}

/** @param {Settings} s */
function editor(s) {
  const positions=s.argv.map((v,i)=>option(String(i+1),(i+1)+" · "+JSON.stringify(v),""));
  if (positions.length<2) return html`<section class="panel pad">
    ${note("该草稿没有两个独立的值位置。请先在新草稿中加入参数值和 seed 或 fold 值。","warn")}
    ${link("new","新建实验","plus")}</section>`;
  return html`<form id="matrix-form" class="panel form-block" autocomplete="off">
    <div class="spread"><h2>参数 × 重复试验</h2><span class="micro">各 2 至 4 项 · 每行一个值 · 保留顺序</span></div>
    <p>从 1 开始数启动参数，不计入口。请分别选中两个值，避开 <code>--lr</code> 等选项名。</p>
    <div class="fields">
      <fieldset><legend>① 参数</legend>
        <label>参数值位置<select name="position" required><option value="">选择原值</option>${positions}</select></label>
        <label>参数候选值<textarea required rows="4" class="mono" name="values" spellcheck="false"
          placeholder="0.001&#10;3e-4" aria-describedby="matrix-values"></textarea></label>
        <p class="micro" id="matrix-values">正数可用科学计数法，最长 32 字符，首位指数 −100 到 100。类别以英文字母开头，可含字母、数字和下划线，区分大小写。</p>
      </fieldset>
      <fieldset><legend>② 重复试验</legend>
        <div class="fields"><label>重复轴<select name="axis">
          <option value="seed">随机种子 seed</option><option value="fold">交叉验证折 fold</option>
        </select></label>
        <label>重复值位置<select name="unit_position" required><option value="">选择原值</option>${positions}</select></label></div>
        <label>重复值<textarea required rows="4" class="mono" name="units" spellcheck="false"
          placeholder="0&#10;17&#10;43" aria-describedby="matrix-units"></textarea></label>
        <p class="micro" id="matrix-units">0 至 999999 的整数，无多余前导零。原值也须符合对应规则。请检查每个 Run 独立写入输出。</p>
      </fieldset>
    </div>
    <div class="spread"><p class="micro">仅核对本机冻结记录。不会选设备、占用资源或提交实验。</p>
      <button type="submit" class="btn primary">预览矩阵</button></div>
  </form><div id="matrix-result" tabindex="-1"></div>`;
}

/** @param {ResearchMatrix} view */
function scope(view) {
  return html`<dl class="facts">
    ${pairRow("参数 · 位置 "+view.position,view.settings.argv[view.position-1]+" → "+view.values.join(" / "))}
    ${pairRow(view.axis+" · 位置 "+view.unit_position,view.settings.argv[view.unit_position-1]+" → "+view.units.join(" / "))}
    ${pairRow("矩阵摘要",html`<code>${view.id}</code>`)}
  </dl>`;
}

/** @param {MatrixMember} item @param {string} axis @param {boolean} saved */
function member(item,axis,saved) {
  const {index,value,unit,current,phase,run}=item;
  const label=phase==="PREVIEW"?"待保存":phase==="WITHDRAWN"?"已移出":
    phase==="REPLANNED"?"已重评":phase==="OBSERVED"?"已有观测":"";
  return html`<li class="matrix-row" aria-label="第 ${index} 项 · ${value} · ${axis} ${unit}">
    <div class="matrix-line">
      <div class="inline"><span class="matrix-no">${index}</span><code>${value}</code></div>
      <span>${axis} <code>${unit}</code></span>
      <div class="inline">${status(phase,label)} ${hash(current || item.draft)}</div>
      ${saved && current && !run && ["DRAFT","REPLANNED"].includes(phase) && html`<div class="actions">
        ${button("load-plan","查看配置","","small",current)}
        ${button("replan","重新评估","","small",current)}
        ${button("withdraw","移出","","small subtle",current)}
      </div>`}
      ${run && link("detail/"+run+"/overview","查看实验 "+short(run),"right")}
    </div>
    <details>
      <summary>第 ${index} 项 · 完整参数与标识</summary>
      <code class="matrix-vector">${JSON.stringify(item.argv)}</code>
      <dl class="facts">
        ${pairRow("输入摘要",item.input)}
        ${pairRow("原始草稿",item.draft)}
        ${current && pairRow("当前计划",current)}
        ${item.confirm && pairRow("计划摘要",item.confirm)}
        ${run && pairRow("Run",run)}
        ${item.attempt && pairRow("Attempt",item.attempt)}
      </dl>
    </details>
  </li>`;
}

/** @param {ResearchMatrix} view */
function rows(view) {
  const {saved,count,values,units}=view;
  return html`<section class="panel">
    <header class="pad">
      <div class="spread"><h2>${saved?"矩阵记录":"核对矩阵"} · ${values.length} × ${units.length} = ${count} 项</h2>
        <div class="actions">${button("copy","复制矩阵摘要","copy","small",view.id)}
          ${saved && button("reload","刷新记录","refresh","small")}
        </div>
      </div>
      ${scope(view)}
      <p class="micro">${saved?"沿原草稿的重评记录追踪到最后一份计划。状态以本机记录为准，不含另建实验和重试。请逐项打开核对有效期与放置。":
        "参数按外层顺序排列。请展开各项核对完整参数，保留摘要便于回查。同一基线和输入再次保存只会返回原记录。"}</p>
    </header>
    <ol aria-label="矩阵成员">${view.rows.map(item=>member(item,view.axis,saved))}</ol>
    <footer class="spread">
      ${saved?html`<p class="micro">已移出的计划保留记录。过期计划请到全部草稿重新评估。</p>
        ${link("queue/drafts","全部草稿与过期计划","list")}`:
        html`<p class="micro">保留原草稿，每项另行评估和批准。</p>
          ${button("matrix-save","核对并保存 "+count+" 份草稿","source","primary",view.id)}`}
    </footer>
  </section>`;
}

/** @param {string} key */
export function content(key) {
  const form=source?.settings && !issue;
  return html`<div class="research-matrix">
    ${issue && html`<section class="panel pad">
      ${issue==="MATRIX_PENDING"?note(message(issue)):problem(issue)}
      ${(issue==="MATRIX_MEMBER" || issue==="MATRIX_DRAFT_REQUIRED") &&
        link("queue/drafts","全部草稿与过期计划","list")}
      ${sha.test(key) && html`<dl class="facts">${pairRow("矩阵摘要",html`<code>${key}</code>`)}</dl>
        ${button("copy","复制矩阵摘要","copy","small",key)}`}
    </section>`}
    ${form && source?.settings?html`
      ${baseline(source.settings,source.id,source.snapshot)}
      ${hints.panel()}
      ${editor(source.settings)}`:
      batch?.saved?html`${baseline(batch.settings,batch.parent,batch.snapshot)}${rows(batch)}`:
      !issue && html`<section class="panel pad">
        <h2>从冻结草稿开始</h2>
        <p>在实验队列选择一个离线草稿，点击「参数矩阵」。选定一个参数和随机种子或交叉验证折，先预览再保存 4 至 16 份独立草稿。不会占用设备或发起运行。</p>
        <div class="actions">${link("queue/drafts","选择离线草稿","list","btn primary")}
          ${link("new","新建实验","plus","btn")}</div>
      </section>`}
    ${!form && issue!=="MATRIX_PENDING" && search(key)}
  </div>`;
}

/** @param {HTMLFormElement} form @param {Plan} base @returns {MatrixSpec} */
function specification(form,base) {
  const fields=new FormData(form);
  /** @param {string} name */
  const lines=name=>String(fields.get(name)).replace(/\n$/,"").split("\n");
  return {plan:base.id,confirm:base.confirm,position:Number(fields.get("position")),values:lines("values"),
    axis:/** @type {"seed"|"fold"} */ (fields.get("axis")),
    unit_position:Number(fields.get("unit_position")),units:lines("units")};
}

/** @param {()=>boolean} viewing */
export async function inspect(viewing) {
  if (!source?.settings || !viewing()) return;
  const base=source,box=byId("argument-result");
  const active=()=>source===base && box.isConnected && viewing();
  try {
    const content=await hints.review(base,box);
    if (!active()) return;
    mount(box,content);
  } catch (error) {
    const code=errorCode(error);
    if (!active()) return;
    mount(box,problem(code));
  }
  box.focus({preventScroll:true});
  box.scrollIntoView({block:"nearest"});
}

/** @param {string} key */
export function apply(key) {
  if (source) hints.apply(source,key);
}

let revision=0;
export function invalidate() {
  revision++;
  batch=reviewed=null;
  mount(byId("matrix-result"),html``);
}

/** @param {HTMLFormElement} form @param {()=>boolean} viewing */
export async function preview(form,viewing) {
  if (!source || !viewing()) return;
  invalidate();
  const spec=specification(form,source);
  const version=revision;
  const box=byId("matrix-result");
  const active=()=>form.isConnected && revision===version && viewing();
  try {
    const result=check(await call("matrix-preview",spec),null);
    if (!active()) return;
    if (result.parent!==spec.plan || result.confirm!==spec.confirm || result.snapshot!==source.snapshot ||
        result.position!==spec.position || result.unit_position!==spec.unit_position || result.axis!==spec.axis ||
        JSON.stringify(result.values)!==JSON.stringify(spec.values) || JSON.stringify(result.units)!==JSON.stringify(spec.units))
      throw new LocalError("REVIEW_REQUIRED");
    reviewed=spec;
    batch=result;
    mount(box,rows(result));
  } catch (error) {
    const code=errorCode(error);
    if (!active()) return;
    mount(box,problem(code));
  }
  box.focus({preventScroll:true});
  box.scrollIntoView({block:"start"});
}

/** @param {string} id */
export async function review(id) {
  const current=batch, spec=reviewed;
  const form=byId("matrix-form");
  if (!source || !current || current.saved || !spec || id!==current.id || !(form instanceof HTMLFormElement))
    throw new LocalError("REVIEW_REQUIRED");
  if (!await open("保存离线矩阵草稿",html`
    <strong>${current.settings.project} · ${current.settings.entry} · ${current.count} 项</strong>
    <p>每项 ${resources(current.settings)} · 时限 ${runtimeLimit(current.settings.seconds)}</p>
    <p>快照 <code>${current.snapshot}</code></p>
    ${scope(current)}
    ${note("仅保存本机草稿。不会选设备或提交运行。若已保存则核对并显示原记录。")}`,
    "确认保存","primary","已核对两个位置的含义、每项资源与独立输出")) return null;
  if (batch!==current || reviewed!==spec || !form.isConnected ||
      JSON.stringify(specification(form,source))!==JSON.stringify(spec))
    throw new LocalError("REVIEW_REQUIRED");
  return {...spec,review:id};
}

/** @param {string} id */
export function pending(id) {
  source=batch=reviewed=null;
  recent=id;
  issue="MATRIX_PENDING";
}

/** @param {MatrixSpec & {review:string}} request */
export async function save(request) {
  try {
    batch=check(await call("matrix-save",request),request.review);
    issue="";
    return true;
  } catch (err) {
    const code=errorCode(err);
    issue=["CONNECTION_LOST","LOCAL_ERROR"].includes(code)?"MATRIX_UNCERTAIN":code;
    return false;
  }
}

/** @param {Dashboard} index @param {string} key @param {string} id */
export function candidate(index,key,id) {
  const row=batch?.rows.find(item=>item.current===id);
  const active=find(index,id);
  if (!batch?.saved || batch.id!==key || !row || row.run || !["DRAFT","REPLANNED"].includes(row.phase) ||
      !active || active.confirm!==row.confirm || active.snapshot!==batch.snapshot || active.input!==row.input)
    return null;
  return active;
}

/** @param {string} code */
export function block(code) {
  batch=null;
  issue=code;
}

/** @param {string} member */
export function related(member) {
  return batch?.saved && batch.rows.some(row=>row.current===member)?batch.id:null;
}
