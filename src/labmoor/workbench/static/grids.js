// Versioned parameter grids belong only to the paired local operator.
import {control,LocalError} from "./api.js";
import {button,byId,empty,hash,html,link,mount,note,option,pairRow,time} from "./common.js";
import {open} from "./dialogs.js";
import {checkedReview,editor,gridLabels,planState,projectFilter,projectName,rate,readGrid} from "./planner.js";

export const errors={
  TEMPLATE_EXISTS:"同一登记下已有这个模板名。请选择追加版本，或另取新名称。",
  TEMPLATE_UNKNOWN:"没有找到这份模板或版本。请返回参数模板列表重新读取。",
  TEMPLATE_CHANGED:"其他客户端已更新模板。本次没有写入。请重新核对最新版和参数差异。",
  TEMPLATE_UNCHANGED:"四项参数都与最新版相同，不能追加重复版本。",
  TEMPLATE_LIMIT:"模板或版本已达本机上限。请查看「服务与诊断」中的当前用量。",
  TEMPLATE_SOURCE:"仅能保存同一登记下的普通计划。保存续训参数前，请先复制为普通草稿。",
  TEMPLATE_DAMAGED:"模板版本、计划来源或摘要不一致。请保留本机数据并核对控制器。"
};
const maxVersion=32;
const fields=/** @type {GridKey[]} */(Object.keys(gridLabels));
const sha=/^[a-f0-9]{64}$/;
const key=/^[a-f0-9]{32}$/;
/** @type {GridTemplate[]} */
let catalogue=[];
/** @type {GridTemplate[]} */
let history=[];
/** @type {GridTemplate|null} */
let selected=null;
/** @type {Record<GridKey,string>|null} */
let edits=null;
let updated=false;

/** @param {LocalHealth} service */
export const supported=service=>[8008,8009,8010,8011].includes(service.schema ?? 0) && Array.isArray(service.features) &&
  service.features.includes("grid-templates-1");

/** @param {unknown} valid */
function check(valid) {
  if (!valid) throw new LocalError("TEMPLATE_DAMAGED");
}

/** @param {number} n */
const positive=n=>Number.isSafeInteger(n) && n>0;

/** @param {GridTemplate} item */
export const route=item=>"grid/"+item.id+"/"+item.version;

/** @param {GridParameters} a @param {GridParameters} b */
function changes(a,b) {
  return fields.filter(k=>{
    const left=a[k],right=b[k];
    if (Array.isArray(left) && Array.isArray(right)) {
      return left.length!==right.length || left.some((v,i)=>v!==right[i]);
    }
    return left!==right;
  });
}

/** @param {GridTemplate} t */
function verify(t) {
  check(t.format==="grid-template-1" && key.test(t.id) && key.test(t.plan) && key.test(t.project) &&
    positive(t.version) && positive(t.head_version) && t.version<=t.head_version && t.head_version<=maxVersion &&
    (t.version===1?t.previous===null:!!t.previous && sha.test(t.previous)) &&
    [t.digest,t.head,t.plan_digest,t.source].every(v=>sha.test(v)) &&
    (t.version===t.head_version)===(t.digest===t.head) &&
    positive(t.revision) && typeof t.name==="string" && !!t.name && Number.isFinite(Date.parse(t.created)) &&
    [t.rates,t.seeds].every(v=>Array.isArray(v) && v.length>0 && v.every(Number.isSafeInteger)) &&
    positive(t.epochs) && Number.isSafeInteger(t.priority));
}

/** @param {LocalPlan} p */
export function checkReference(p) {
  const ref=p.template;
  if (!ref || !key.test(ref.id) || !positive(ref.version) || ref.version>maxVersion ||
      !sha.test(ref.digest) || !sha.test(ref.head) || p.after!==null || p.continuation ||
      !Array.isArray(ref.changed) || ref.changed.some((k,i)=>!fields.includes(k) ||
        (i>0 && fields.indexOf(k)<=fields.indexOf(ref.changed[i-1])))) throw new LocalError("TEMPLATE_DAMAGED");
  return ref;
}

/** @param {LocalQuery} query */
async function heads(query) {
  const page=await control("templates",query);
  check(page.items.length<=(query.limit ?? 20) && new Set(page.items.map(t=>t.id)).size===page.items.length &&
    (page.next===null || (positive(page.next) && (!query.before || page.next<query.before))));
  for (const item of page.items) {
    verify(item);
    check(item.version===item.head_version && (!query.project || item.project===query.project));
  }
  return page;
}

/** @param {LocalQuery} query */
export async function readList(query) {
  const page=await heads(query);
  catalogue=page.items;
  return page.next;
}

/** @param {string} id */
async function versions(id) {
  // One response covers the entire chain (at most 32), including the selected head.
  const {items,next}=await control("templates",{template:id,limit:maxVersion});
  check(next===null);
  const head=items[0];
  for (const [i,item] of items.entries()) {
    verify(item);
    const prior=items[i+1];
    check(item.id===id && item.name===head.name && item.project===head.project && item.source===head.source &&
      item.head===head.digest && item.head_version===items.length && item.version===items.length-i &&
      item.previous===(prior?.digest ?? null) && (!prior || changes(prior,item).length>0));
  }
  return items;
}

/** @param {string} id @param {number} version @param {boolean} keep */
export async function readVersion(id,version,keep) {
  const chain=await versions(id);
  const row=chain.find(t=>t.version===version) || null;
  const old=keep && selected?.id===id && selected.version===version?selected:null;
  if (old) check(row && old.digest===row.digest && old.head_version<=row.head_version &&
    chain.some(t=>t.version===old.head_version && old.head===t.digest));
  else edits=null;
  updated=!!old && old.head!==row?.head;
  history=chain;
  selected=row;
}

/** @param {GridParameters} row @param {GridKey} field */
function value(row,field) {
  if (field==="rates") return row.rates.map(rate).join(", ");
  if (field==="seeds") return row.seeds.join(", ");
  return String(row[field]);
}

/** @param {GridParameters} before @param {GridParameters} after
 * @param {string} left @param {string} right */
function comparison(before,after,left,right) {
  const changed=changes(before,after);
  return html`<table class="grid-diff" aria-label="${left}与${right}的参数差异">
    <thead><tr><th scope="col">参数</th><th scope="col">${left}</th><th scope="col">${right}</th></tr></thead>
    <tbody>${fields.map(field=>html`<tr data-field="${field}" data-changed="${String(changed.includes(field))}">
      <th scope="row">${gridLabels[field]}</th>
      <td>${value(before,field)}</td>
      <td>${changed.includes(field)?html`<strong>${value(after,field)}</strong>`:
        html`<span class="muted">不变</span>`}</td>
    </tr>`)}</tbody></table>`;
}

/** @param {GridParameters} t */
function settings(t) {
  return html`<dl class="facts">${fields.map(k=>pairRow(gridLabels[k],value(t,k)))}</dl>`;
}

/** @param {GridTemplate} t */
function proof(t) {
  return html`<dl class="facts">
    ${pairRow("模板 ID",hash(t.id))}
    ${pairRow("版本摘要 · v"+t.version,hash(t.digest))}
    ${t.previous && pairRow("前一版摘要",hash(t.previous))}
    ${t.version!==t.head_version && pairRow("最新版 · v"+t.head_version,hash(t.head))}
    ${pairRow("内置程序",hash(t.source))}
    ${pairRow("来源计划",hash(t.plan))}
    ${pairRow("计划摘要",hash(t.plan_digest))}
    ${pairRow("保存时决定版本","#"+t.revision)}
  </dl>`;
}

/** @param {LocalProject[]} projects @param {string} scope @param {number} page @param {number|null} next */
export function list(projects,scope,page,next) {
  return html`<div class="spread local-filters">
    ${projectFilter(projects,scope)}
    <span class="micro">仅本机操作员 · 每份展示最新版本</span>
  </div>
  <section class="panel grid-library">
    <header class="panel-heading">
      <h2>已保存的模板</h2><span class="micro">按最近保存时间倒序</span>
    </header>
    ${catalogue.length?html`<ul class="local-list">${catalogue.map(t=>html`<li data-template="${t.id}">
      <div>
        <div class="inline"><a class="run-link" href="#${route(t)}">${t.name}</a>
          <span class="grid-badge">v${t.version}</span></div>
        <span class="sub">${projectName(projects,t.project)} · ${time(t.created,true)}</span>
      </div>
      <div>
        <strong>${t.rates.length*t.seeds.length} 个变体 · ${t.epochs} 轮 · 优先级 ${t.priority}</strong>
        <span class="sub">种子 ${value(t,"seeds")} · 学习率 ${value(t,"rates")}</span>
      </div>
      ${link(route(t),"查看与复用","right","btn small")}
    </li>`)}</ul>`:empty("还没有匹配的模板",
      "在「草稿与审批」中找到普通计划，选择「保存为模板」。以后可从任一版本建立新草稿。","nodes")}
  </section>
  <nav class="actions end local-pager" aria-label="模板分页">
    ${button("previous","上一页","back","small","",page===1)}
    <span class="micro">第 ${page} 页</span>
    ${button("next","下一页","right","small","",next===null)}
  </nav>
  <p class="micro">模板只保留四项参数和来源。每份最多 32 版，可以追加，不能覆盖、改名或删除。其他客户端保存后，请回到首页刷新。</p>
  ${page>1 && button("grid-first","回到模板首页","back","small subtle")}`;
}

/** @param {GridTemplate} row */
function versionsList(row) {
  return html`<section class="panel grid-history">
    <header class="panel-heading"><h2>版本记录</h2><span class="micro">共 ${history.length} 版 · 相对此前一版</span></header>
    <ol class="local-list">${history.map((t,i)=>{
      const prior=history[i+1];
      const current=t.version===row.version;
      return html`<li data-version="${t.version}" aria-current="${current?"true":"false"}">
        <div class="grid-entry">
          <strong>v${t.version}</strong>
          <span>${prior?changes(prior,t).map(k=>gridLabels[k]).join("、")+" 有改动":"首次保存"}</span>
          ${current?html`<span class="state good">已选</span>`:
            button("grid-select","选用此版","right","small",String(t.version))}
        </div>
        <div class="inline micro">${time(t.created,true)} · 版本摘要 ${hash(t.digest)}
          <span>决定 #${t.revision}</span>
        </div>
        <details class="grid-evidence">
          <summary>参数与来源</summary>
          ${prior?comparison(prior,t,"v"+prior.version,"v"+t.version):settings(t)}
          ${proof(t)}
          ${button("grid-plan","查看来源计划","flask","small",String(t.version))}
        </details>
      </li>`;
    })}</ol>
  </section>`;
}

/** @param {LocalProject[]} projects */
export function detail(projects) {
  const t=selected;
  if (!t) return html`<section class="panel pad">${note(errors.TEMPLATE_UNKNOWN,"warn")}
    ${link("grids","返回参数模板","back")}</section>`;
  const project=projects.find(p=>p.id===t.project);
  check(project && project.source===t.source);
  return html`<div id="grid-template" data-template="${t.id}" data-version="${t.version}" data-head="${t.head}">
    <section class="panel pad grid-title">
      <div>
        <div class="inline"><h2>${t.name}</h2>
          <span class="grid-badge">${t.version===t.head_version?"最新版":"历史版"} · v${t.version}</span></div>
        <div class="inline micro">${projectName(projects,t.project)} · ${hash(t.project)} · ${time(t.created,true)}</div>
      </div>
      <label class="local-filter">使用版本
        <select id="grid-version">${history.map(v=>option(String(v.version),
          "v"+v.version+(v.version===t.head_version?" · 最新":""),String(t.version)))}</select>
      </label>
      <details class="grid-evidence">
        <summary>核对来源与版本摘要</summary>
        ${proof(t)}
        ${button("grid-plan","查看来源计划","flask","small",String(t.version))}
      </details>
    </section>
    ${updated && note("其他客户端已追加到 v"+t.head_version+"。已保留当前选择与输入，请重新核对。","warn")}
    ${editor(projects,t.project,t,t)}
    ${versionsList(t)}
  </div>`;
}

/** @param {HTMLFormElement} form @param {GridKey} name */
function field(form,name) {
  const element=form.elements.namedItem(name);
  if (!(element instanceof HTMLInputElement)) throw new LocalError("INVALID_REQUEST");
  return element;
}

/** @param {HTMLFormElement} form */
export function update(form) {
  const t=selected;
  if (!t) return;
  const values={seeds:field(form,"seeds").value,rates:field(form,"rates").value,
    epochs:field(form,"epochs").value,priority:field(form,"priority").value};
  edits=fields.every(k=>values[k]===value(t,k))?null:values;
  const panel=byId("grid-summary");
  try {
    const data=readGrid(form);
    const changed=changes(t,data);
    const count=data.seeds.length*data.rates.length;
    mount(panel,html`<h2>${changed.length?"核对参数改动":"沿用原参数"}</h2>
      <div class="local-total"><strong>${count}</strong> 个变体 · ${changed.length} 项参数改动</div>
      ${comparison(t,data,"v"+t.version,"新草稿")}
      ${count>16?note("超过 16 个变体，请调整种子或学习率。","warn"):html`<p class="micro">
        ${t.version===t.head_version?"当前选中最新版。":
          "选中历史版 v"+t.version+"，当前最新版为 v"+t.head_version+"。"}创建草稿不会改变模板。</p>`}`);
  } catch {
    mount(panel,note("请按逗号分隔数值，学习率最多三位小数。","warn"));
  }
}

/** @param {HTMLFormElement} form */
export function restore(form) {
  if (edits) for (const k of fields) field(form,k).value=edits[k];
  update(form);
}

/** @param {number} version */
export async function switchTo(version) {
  const row=history.find(t=>t.version===version);
  if (!row || row.version===selected?.version) return;
  if (!edits || await open("切换模板版本",note("切换到 v"+version+" 将放弃当前未保存的参数改动。","warn"),
    "切换版本")) return route(row);
}

export async function reset() {
  const form=byId("local-grid");
  if (!selected || !(form instanceof HTMLFormElement)) return;
  if (edits && !await open("还原模板参数",note("将放弃当前改动，恢复到 v"+selected.version+" 的全部参数。","warn"),
    "还原参数")) return;
  form.reset();
  update(form);
  field(form,"seeds").focus();
}

/** @param {number} version */
export async function original(version) {
  const t=history.find(row=>row.version===version);
  if (!t) throw new LocalError("TEMPLATE_UNKNOWN");
  const {items}=await control("plans",{project:t.project,plan:t.plan,limit:1});
  const plan=items[0];
  if (!plan || checkedReview(plan).revision<t.revision || plan.id!==t.plan || plan.digest!==t.plan_digest ||
      plan.project!==t.project || plan.source!==t.source || plan.continuation || changes(t,plan).length) {
    throw new LocalError("TEMPLATE_DAMAGED");
  }
  if (edits && !await open("查看来源计划",
    note("打开原计划将放弃当前未保存的参数改动。新版模板不会改变原计划。","warn"),"查看来源")) return;
  return plan;
}

/** @param {LocalPlan} p @param {LocalProject[]} projects */
export async function origin(p,projects) {
  const ref=checkReference(p);
  const chain=await versions(ref.id);
  const row=chain.find(v=>v.version===ref.version);
  const atCreation=chain.find(v=>v.digest===ref.head);
  if (!row || !atCreation || atCreation.version<row.version || row.digest!==ref.digest ||
      p.project!==row.project || p.source!==row.source || changes(row,p).join()!==ref.changed.join()) {
    throw new LocalError("TEMPLATE_DAMAGED");
  }
  if (!await open("核对模板来源",html`<h3>${row.name} · v${row.version}</h3>
    <p>${projectName(projects,row.project)} · 建草稿时最新为 v${atCreation.version}，当前最新为 v${row.head_version}。</p>
    ${comparison(row,p,"所选版本","此计划")}
    <dl class="facts">
      ${pairRow("所选版本",hash(ref.digest))}
      ${pairRow("当时最新版",hash(ref.head))}
      ${pairRow("计划 ID",hash(p.id))}
      ${pairRow("计划摘要",hash(p.digest))}
    </dl>
    <p>当前计划独立于模板。选用历史版本不会更改原计划。</p>`,"打开所选版本")) return;
  return route(row);
}

/** @param {string} project */
async function available(project) {
  // At most 128 templates per root. Stop on a changing or invalid page boundary.
  /** @type {GridTemplate[]} */
  const all=[];
  let before=0;
  for (let n=0;n<3;n++) {
    const page=await heads({project,limit:50,...(before?{before}:{})});
    all.push(...page.items);
    if (page.next===null) {
      check(all.length<=128 && new Set(all.map(t=>t.id)).size===all.length);
      return all;
    }
    before=page.next;
  }
  throw new LocalError("TEMPLATE_CHANGED");
}

/** @param {GridTemplate|undefined} target @param {LocalPlan} p */
function savePreview(target,p) {
  return target?html`
    <div class="spread"><h3>${target.name}</h3><span class="grid-badge">v${target.version} → v${target.version+1}</span></div>
    ${comparison(target,p,"v"+target.version,"新版本")}
    <p class="micro">当前最新版 SHA-256</p><code id="grid-head">${target.head}</code>`:
    html`<h3>新模板 · v1</h3>${settings(p)}`;
}

/** @param {LocalPlan} p @param {LocalProject[]} projects @param {()=>string} once */
export async function save(p,projects,once) {
  if (p.continuation) throw new LocalError("TEMPLATE_SOURCE");
  const r=checkedReview(p);
  const all=await available(p.project);
  if (document.visibilityState!=="visible" || location.hash!=="#plans") return;
  const decision=open("保存为参数模板",html`
    <h3>${projectName(projects,p.project)} · ${planState(p)}</h3>
    <p class="micro">来源计划 ${hash(p.id)} · 审阅版本 #${r.revision} · 程序 ${hash(p.source)}</p>
    ${p.after && note("当前计划依赖任务 "+p.after+"。模板不保留此前置任务。","warn")}
    ${p.review_blocker && note("此计划当前无法执行。模板只保存参数，使用时仍须核对当前登记和内置程序。","warn")}
    <div class="dialog-fields grid-save">
      <label>保存方式
        <select id="grid-destination">
          <option value="">新建命名模板</option>
          ${all.map(t=>option(t.id,"追加到 "+t.name+" · v"+t.version,""))}
        </select>
      </label>
      <label id="grid-name-wrap">模板名称
        <input id="grid-name" maxlength="48" required autocomplete="off" placeholder="例如 验证集基线">
        <span class="sub">同一登记下不可重名。名称会保留在本机和备份中，请勿填写隐私。</span>
      </label>
      <div id="grid-save-preview" aria-live="polite">${savePreview(undefined,p)}</div>
      <p id="grid-save-warning" role="alert"></p>
    </div>
    <p>来源计划 SHA-256</p>
    <pre class="code-block confirm-digest">${p.digest}</pre>
    <p>保留参数和来源，不继承前置任务、检查点、批准或授权。不能覆盖、改名或删除已保存的版本。</p>`,
    "保存模板","primary","我已核对来源和参数，确认保存到本机");
  const destination=byId("grid-destination"),name=byId("grid-name");
  const confirm=byId("dialog-approve"),ack=byId("acknowledge");
  if (!(destination instanceof HTMLSelectElement && name instanceof HTMLInputElement &&
      confirm instanceof HTMLButtonElement && ack instanceof HTMLInputElement)) return;
  const chosen=()=>all.find(t=>t.id===destination.value);
  const validate=()=>{
    const t=chosen();
    let issue="";
    if (t) {
      if (t.version>=maxVersion) issue="此模板已达 32 版上限，可另存为新模板。";
      else if (!changes(t,p).length) issue=errors.TEMPLATE_UNCHANGED;
    } else if (all.some(item=>item.name===name.value.trim())) issue=errors.TEMPLATE_EXISTS;
    else if (name.value.trim()!==name.value) issue="名称首尾不能留空格。";
    const warning=byId("grid-save-warning");
    warning.textContent=issue;
    warning.hidden=!issue;
    confirm.disabled=!!issue || !ack.checked || (!t && !name.value.trim());
  };
  destination.onchange=()=>{
    const t=chosen();
    ack.checked=false;
    name.disabled=!!t;
    byId("grid-name-wrap").hidden=!!t;
    confirm.textContent=t?"追加版本":"保存模板";
    mount(byId("grid-save-preview"),savePreview(t,p));
    validate();
  };
  name.oninput=()=>{ack.checked=false;validate();};
  ack.onchange=validate;
  validate();
  if (!await decision || !ack.checked || document.visibilityState!=="visible" || location.hash!=="#plans") return;
  const prior=chosen();
  const plan={plan:p.id,digest:p.digest,revision:r.revision};
  const write=prior?{template:prior.id,head:prior.head}:{name:name.value};
  const {template:t}=await control("template-save",{...plan,...write,request:once()});
  verify(t);
  check(t.project===p.project && t.plan===p.id && t.plan_digest===p.digest && t.revision===r.revision &&
    t.source===p.source && !changes(p,t).length && t.digest===t.head &&
    (prior?t.id===prior.id && t.version===prior.version+1 && t.previous===prior.digest && t.name===prior.name:
      t.version===1 && t.name===name.value));
  return t;
}

/** @param {HTMLFormElement} form @param {LocalProject[]} projects @param {()=>string} once */
export async function apply(form,projects,once) {
  const t=selected;
  if (!t) throw new LocalError("TEMPLATE_UNKNOWN");
  const grid=readGrid(form);
  check(grid.project===t.project && !grid.after && location.hash==="#"+route(t));
  const changed=changes(t,grid);
  const count=grid.seeds.length*grid.rates.length;
  const accepted=await open("核对模板草稿",html`
    <h3>${t.name} · v${t.version}</h3>
    <p>${projectName(projects,t.project)} · ${count} 个变体 · ${changed.length} 项参数改动</p>
    ${t.version!==t.head_version && note("正在使用历史版 v"+t.version+"。当前最新版为 v"+t.head_version+"。","warn")}
    ${comparison(t,grid,"v"+t.version,"新草稿")}
    <dl class="facts">
      ${pairRow("登记 / 模板",html`<span class="inline end">${hash(t.project)} / ${hash(t.id)}</span>`)}
      ${pairRow("内置程序",hash(t.source))}
      ${pairRow("模板来源计划",hash(t.plan))}
      ${pairRow("保存时决定版本","#"+t.revision)}
    </dl>
    <p>所选版本 SHA-256</p>
    <pre class="code-block confirm-digest">${t.digest}</pre>
    ${t.version!==t.head_version && html`<p>最新版 SHA-256</p><code id="grid-head">${t.head}</code>`}
    ${note("新草稿使用当前运行环境，无前置任务或检查点。不会继承送审、批准或授权，也不会改动模板或启动任务。")}`,
    "保存新草稿","primary","我已核对项目、模板版本和参数改动");
  if (!accepted || !form.isConnected || location.hash!=="#"+route(t) || document.visibilityState!=="visible") return;
  const overrides=Object.fromEntries(changed.map(k=>[k,grid[k]]));
  const {plan}=await control("template-apply",{template:t.id,version:t.version,digest:t.digest,
    head:t.head,...overrides,request:once()});
  const origin=checkReference(plan);
  check(plan.state==="DRAFT" && plan.expires===null && key.test(plan.id) && sha.test(plan.digest) &&
    plan.actor==="operator" && plan.project===t.project && plan.source===t.source && sha.test(plan.runtime || "") &&
    !changes(grid,plan).length && origin.id===t.id && origin.version===t.version && origin.digest===t.digest &&
    origin.head===t.head && origin.changed.join()===changed.join());
  return plan;
}

/** @param {LocalDiagnostics["diagnostics"]["storage"]} storage */
export function validCounts(storage) {
  const {templates,template_versions:versions,template_limit,template_versions_limit}=storage;
  return template_limit===128 && template_versions_limit===1024 && templates!==undefined &&
    versions!==undefined && Number.isSafeInteger(templates) && Number.isSafeInteger(versions) &&
    templates>=0 && templates<=template_limit && versions>=templates && versions<=template_versions_limit;
}
