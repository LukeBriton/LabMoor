// The local parser owns tag recognition and metric semantics. Display only its bounded projection.
import {LocalError} from "./api.js";
import {button,byId,html,note,option,pairRow} from "./common.js";
import {digest,names,splits} from "./measurements.js";

export const kinds={"event-catalog":"TensorBoard 标签目录",tensorboard:"TensorBoard 标量转换"};
export const problems={
  TENSORBOARD_FORMAT:"请使用完整、未压缩的单个事件文件。须含 brain.Event:2 文件头，末帧不能截断。",
  TENSORBOARD_CRC:"帧长度或内容校验失败。请在写入停止后重新核对原件。",
  TENSORBOARD_LIMIT:"请核对上限。原件 4 MiB、16,384 帧、单帧 1 MiB、32,768 个值、128 个标量标签，索引 8 MiB。",
  TENSORBOARD_UNSUPPORTED:"文件含不支持的事件、会话或数据形式。请分开不同训练会话，选择兼容的标量文件。",
  TENSORBOARD_MAPPING:"请按目录中的编号填写 N:split:metric。每个编号和每个拆分内的目标指标只能使用一次。",
  TENSORBOARD_CONFLICT:"同一片段、拆分和步号的同一指标有不同值。请核对来源和重启位置，不会自动覆盖。",
  TENSORBOARD_RESTART:"请按含文件头的帧号核对重启位置。新片段第一帧须有选中的标量。",
  TENSORBOARD_EMPTY:"没有可导出的指标。请先查看标签目录，再按编号选择映射，并核对零学习率选项。",
  TENSORBOARD_NUMBER:"标量数值或步号无效。请检查有限数值、比例、非负整数步号和指标单位。",
  EVENT_SOURCE_CHANGED:"原件与标签目录的摘要不同。请重新选择文件并核对目录，原映射不能用于其他文件。"
};

const sha=/^[0-9a-f]{64}$/;
/** @type {WeakMap<HTMLFormElement,{sha256:string,tags:string[]}>} */
const bound=new WeakMap();
const visible=new Set(["lr"]);
for (const split of Object.keys(splits)) {
  for (const field of [...Object.keys(names),"acc"]) {
    visible.add(split+"/"+field).add(split+"_"+field).add(field+"/"+split)
      .add(field[0].toUpperCase()+field.slice(1)+"/"+split).add("step/split_"+split+"/"+field);
    if (split==="val") visible.add("step/split_validation/"+field).add("step/split_valid/"+field);
  }
}

/** @param {string} kind */
export const isEvent=kind=>Object.hasOwn(kinds,kind);

/** @param {unknown} condition */
function check(condition) {
  if (!condition) throw new LocalError("PREVIEW_CHANGED");
}

/** @param {object} value @param {string} fields */
function exact(value,fields) {
  const keys=fields.split(" ");
  check(value && !Array.isArray(value) && Object.keys(value).length===keys.length &&
    keys.every(key=>Object.hasOwn(value,key)));
}

/** @param {number} value @param {number} [max] */
const natural=(value,max=32768)=>Number.isSafeInteger(value) && value>=0 && value<=max;

/** @param {EventCatalog|EventConversion} result */
function source(result) {
  exact(result.source,"records sha256 size tags");
  check(natural(result.source.tags,128) && natural(result.ignored.events,result.source.records) &&
    natural(result.ignored.values));
}

/** @param {EventCatalog} result */
export async function validateCatalog(result) {
  source(result);
  exact(result,"digest format ignored source tags");
  exact(result.ignored,"events values");
  check(Array.isArray(result.tags) && result.tags.length===result.source.tags);
  const seen=new Set();
  let total=result.ignored.values;
  for (const [i,item] of result.tags.entries()) {
    exact(item,"count first last name sha256 tag");
    check(item.tag===i+1 && typeof item.sha256==="string" && sha.test(item.sha256) && !seen.has(item.sha256) &&
      natural(item.count) && item.count>0 && natural(item.first,item.last) && item.first>=2 &&
      natural(item.last,result.source.records));
    if (item.name!==null) {
      check(visible.has(item.name) && await digest(new TextEncoder().encode(item.name))===item.sha256);
    }
    total+=item.count;
    seen.add(item.sha256);
  }
  check(total<=32768);
}

/** @param {EventConversion} result @param {PreviewInput} input @param {HTMLFormElement} form */
export function validateMapping(result,input,form) {
  source(result);
  exact(result,"digest duplicates format groups ignored mapping merged output provenance restart_at source");
  exact(result.ignored,"events unmapped values zero_lr");
  exact(result.mapping,"omit_zero_lr tags");
  check(natural(result.merged) && natural(result.duplicates) && natural(result.ignored.unmapped) &&
    natural(result.ignored.zero_lr) && result.mapping.omit_zero_lr===input.omit_zero_lr &&
    Array.isArray(result.mapping.tags) && result.mapping.tags.length>0 &&
    result.mapping.tags.length<=result.source.tags);
  const catalog=bound.get(form);
  if (catalog) check(result.source.sha256===catalog.sha256 && result.source.tags===catalog.tags.length);
  const ids=new Set(),targets=new Set();
  const actual=result.mapping.tags.map(item=>{
    exact(item,"metric sha256 split tag");
    const target=item.split+":"+item.metric;
    check(natural(item.tag,result.source.tags) && item.tag>0 && !ids.has(item.tag) &&
      typeof item.sha256==="string" && sha.test(item.sha256) && (!catalog || catalog.tags[item.tag-1]===item.sha256) &&
      typeof item.split==="string" && typeof item.metric==="string" && Object.hasOwn(splits,item.split) &&
      Object.hasOwn(names,item.metric) && !targets.has(target));
    ids.add(item.tag);
    targets.add(target);
    return item.tag+":"+target;
  });
  if (input.mappings) check(actual.sort().join()===input.mappings.slice().sort().join());
}

export function controls() {
  return html`<div id="event-options" hidden>
    <label>标签映射<textarea name="tags" rows="4" maxlength="4096" spellcheck="false"
      aria-describedby="event-map-hint" placeholder="1:train:loss&#10;2:val:accuracy"></textarea></label>
    <p class="micro" id="event-map-hint">留空按内置名称识别。填写后完全替代默认映射，每行一个 N:split:metric。
      N 是此文件标签目录中的编号，从 1 开始。拆分为 train、val 或 test。</p>
    <p class="micro" id="event-bound" role="status"></p>
    <details><summary>可用指标与默认名称</summary>
      <p class="micro">指标可选 loss、accuracy、f1、uar、lr、epoch、samples、elapsed_s。
        比例按 0–1，epoch 与 samples 须为整数。默认可识别 train/loss、val_acc、Loss/train、
        step/split_val/accuracy 等名称。请用目录核实实际编号与摘要。</p>
    </details>
    ${button("preview-catalog","从目录选择标签","list","small")}
  </div>`;
}

/** @param {HTMLFormElement} form @param {boolean} changed */
export function reset(form,changed) {
  const field=form.elements.namedItem("tags");
  if (!(field instanceof HTMLTextAreaElement)) return;
  const replaced=changed && (bound.has(form) || !!field.value);
  bound.delete(form);
  field.value="";
  const starts=form.elements.namedItem("starts"),omit=form.elements.namedItem("omit");
  if (starts instanceof HTMLInputElement) starts.value="";
  if (omit instanceof HTMLInputElement) omit.checked=false;
  if (replaced || !changed) byId("event-bound").textContent=
    replaced?"已更换文件，原映射及选项已清除。请重新核对标签目录。":"";
}

/** @param {HTMLFormElement} form @param {string} fileHash */
export function verifySource(form,fileHash) {
  const catalog=bound.get(form);
  if (catalog && catalog.sha256!==fileHash) throw new LocalError("EVENT_SOURCE_CHANGED");
}

/** @param {string} label @param {Record<string,string>} options @param {number} n @param {string} key */
function choice(label,options,n,key) {
  return html`<label>${label}
    <select name="${key}-${n}" aria-label="标签 ${n} 的${label}">
      <option value="">不选</option>
      ${Object.entries(options).map(([name,text])=>option(name,name+" · "+text,""))}
    </select>
  </label>`;
}

/** @param {EventCatalog} result @param {(name:string,sha:string)=>ReturnType<typeof html>} fingerprint */
export function catalog(result,fingerprint) {
  const {ignored,source,tags}=result;
  return html`<section class="panel pad event-catalog">
    <header class="spread"><h2>标量标签目录 · ${source.tags} 项</h2>
      <span class="micro">${source.records} 帧 · ${source.size} B · 未登记</span>
    </header>
    <div class="preview-grid">
      ${fingerprint("原件 SHA-256",source.sha256)}
      ${fingerprint("目录摘要",result.digest)}
    </div>
    <p>忽略 ${ignored.events} 个事件、${ignored.values} 个值。目录只说明文件中有哪些受支持的标量，未核验可否导入。</p>
    ${!tags.length?note("没有可映射的标量标签。请选择其他已停止写入的事件文件。","warn"):html`
      <p>按首次出现编号，帧号含第 1 帧文件头。仅显示内置名称，其他标签请在原件中按 UTF-8 字节的 SHA-256 核实。
        可直接使用默认映射，或为需要的标签选择拆分与指标。自选会替代全部默认映射。</p>
      <form id="event-map" autocomplete="off">
        <ol>
          ${tags.map(item=>html`<li>
            <div><div class="inline"><strong>${item.tag} · ${item.name || "名称已隐藏"}</strong>
              <span class="micro">${item.count} 次 · 首帧 ${item.first} · 末帧 ${item.last}</span></div>
              <code title="标签 SHA-256">${item.sha256}</code>
            </div>
            ${choice("拆分",splits,item.tag,"split")}
            ${choice("指标",names,item.tag,"metric")}
          </li>`)}
        </ol>
        <footer>
          <div class="spread"><p class="micro">仅填写表单。重新确认后才会再次发送原件进行转换。</p>
            <div class="actions">
              ${button("preview-default","使用默认映射","","small")}
              ${button("preview-tags","采用已选映射","check","small primary")}
            </div>
          </div>
          <p id="event-map-status" role="status"></p>
        </footer>
      </form>`}
  </section>`;
}

/** @param {EventCatalog} result @param {boolean} custom */
export function selected(result,custom) {
  if (!custom) return [];
  const form=byId("event-map");
  if (!(form instanceof HTMLFormElement)) return null;
  const mapping=[],targets=new Set();
  const where=byId("event-map-status");
  for (const {tag} of result.tags) {
    const split=form.elements.namedItem("split-"+tag),metric=form.elements.namedItem("metric-"+tag);
    if (!(split instanceof HTMLSelectElement && metric instanceof HTMLSelectElement)) return null;
    const target=split.value+":"+metric.value;
    if (!split.value && !metric.value) continue;
    if (!Object.hasOwn(splits,split.value) || !Object.hasOwn(names,metric.value) || targets.has(target)) {
      where.textContent="标签 "+tag+(targets.has(target)?" 的拆分与指标组合已被选择。":" 需要同时选择拆分和指标。");
      (!split.value?split:metric).focus();
      return null;
    }
    targets.add(target);
    mapping.push(tag+":"+target);
  }
  if (!mapping.length) {
    where.textContent="请至少选择一个标签，或使用默认映射。";
    form.querySelector("select")?.focus();
    return null;
  }
  return mapping;
}

/** @param {EventCatalog} catalog @param {string[]} mapping */
export function apply(catalog,mapping) {
  const form=byId("preview-form");
  if (!(form instanceof HTMLFormElement)) return;
  const field=form.elements.namedItem("tags");
  if (!(field instanceof HTMLTextAreaElement)) return;
  bound.set(form,{sha256:catalog.source.sha256,tags:catalog.tags.map(item=>item.sha256)});
  field.value=mapping.join("\n");
  byId("event-bound").textContent="已绑定原件 "+catalog.source.sha256.slice(0,12)+"… · "+
    (mapping.length?"已填入 "+mapping.length+" 个映射":"按内置名称识别")+"。尚未发送转换请求。";
  field.focus({preventScroll:true});
  field.scrollIntoView({block:"center"});
}

/** @param {EventConversion} result */
export function mapping(result) {
  const {ignored}=result;
  return html`<dl class="facts">
    ${pairRow("重启帧号",result.restart_at.join(", ") || "无")}
    ${pairRow("零学习率",result.mapping.omit_zero_lr?"已省略 "+ignored.zero_lr+" 项":"未启用省略")}
    ${pairRow("合并与去重","合并 "+result.merged+" 次 · 等值重复 "+result.duplicates+" 项")}
    ${pairRow("忽略统计",ignored.events+" 个事件 · "+ignored.values+" 个值 · 未映射 "+ignored.unmapped+" 项")}
  </dl>
  <h3>已采用的标签映射</h3>
  <ul class="event-mapping">${result.mapping.tags.map(t=>html`<li>
    <strong>${t.tag} → ${t.split} · ${t.metric}</strong>
    <code title="标签 SHA-256">${t.sha256}</code>
  </li>`)}</ul>
  <p class="micro">按原始 step 分组，不按时间补步。请核对标签摘要和单位。来源索引可追溯帧号、字节范围、帧内序号和数值精度。</p>`;
}
