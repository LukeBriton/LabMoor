import {
  button, hash, html, icon, link, note, option, pairRow, runtimeLimit, short, time
} from "./common.js";

/** @param {SourceRef} source @param {Settings} settings @param {string} template @returns {SourceSelection} */
export function selection(source,settings,template) {
  return {source,files:[...settings.files],mode:source.mode,template};
}

/** @param {SourceRef["mode"]} mode */
const origin=mode=>mode==="frozen"?"冻结快照":"当前源码";

/** @param {Baseline|null} base @param {Variant|null} variant */
export function ancestry(base,variant) {
  return html`${base && [
    pairRow("复用方式",origin(base.source.mode)),
    pairRow("来源快照",hash(base.source.snapshot)),
    pairRow("与来源相比",[base.changed?"源码已变化":"源码一致",
      base.different_inputs?"输入已变化":"输入一致",
      base.different_environment===null?"环境待核对":base.different_environment?"环境已变化":"环境一致"
    ].join(" · "))
  ]}
  ${variant && [
    pairRow("变体组",hash(variant.group)),
    pairRow("参数变体",variant.index+" / "+variant.count+" · 第 "+variant.position+" 项"),
    pairRow("来源计划",hash(variant.parent))
  ]}`;
}

/** @param {Recipe} row */
function item(row) {
  return html`<li class="recipe">
    <div class="recipe-name"><strong>${row.label}</strong>
      <span class="micro">${row.project} · ${row.entry} · ${row.files} 个文件</span></div>
    <div>${row.environment || "系统 Python"} · ${row.gpu_count>2?row.gpu_count+" 卡 GPU":row.gpu_count===2?"双卡 GPU":row.gpu_count?"单卡 GPU":"CPU"}
      <span class="sub">${row.group} · ${runtimeLimit(row.seconds)}</span></div>
    <div><span>${origin(row.source.mode)} · ${hash(row.source.snapshot,9)}</span>
      <span class="sub">保存于 ${time(row.created)}</span></div>
    <div class="actions">
      ${!row.archived && button("use-template","载入","plus","small",row.id,!row.available,
        row.available?"载入配置并重新预览":"模板含当前不可展示的配置")}
      ${button("template-state",row.archived?"恢复":"归档","","subtle small",row.id)}
    </div>
  </li>`;
}

/** @param {Dashboard} data */
export function recipes(data) {
  const rows=data.templates.filter(r=>!r.archived);
  const past=data.templates.filter(r=>r.archived);
  return html`<section class="section recipes">
    <header class="section-heading"><div><h2>实验模板</h2>
      <span class="micro">${rows.length} 个可选 · 只保留配置和源码引用</span></div>
      ${link("runs","从实验记录保存","flask","btn small")}</header>
    ${rows.length?html`<ul class="panel">${rows.map(item)}</ul>`:
      note("可从实验详情或放置预览保存模板。载入后需要重新核对资源和放置。")}
    ${past.length>0 && html`<details class="archive"><summary>已归档 · ${past.length}</summary>
      <ul class="panel">${past.map(item)}</ul></details>`}
  </section>`;
}

/** @param {Dashboard} data */
export function shortcuts(data) {
  const rows=data.templates.filter(r=>!r.archived && r.available);
  if (!rows.length) return html``;
  return html`<div class="recipe-select">
    ${icon("copy",18)}
    <select id="recipe" aria-label="选择已有模板">
      ${option("","选择模板以替换当前配置","")}
      ${rows.map(r=>option(r.id,r.label+" · "+r.project+" · "+origin(r.source.mode),""))}
    </select>
    ${button("use-template","载入模板","","small","",true)}
    ${link("projects","管理模板")}
  </div>`;
}

/** @param {SourceSelection|null} base */
export function sourceChoice(base) {
  if (!base) return html``;
  const locked=base.mode==="frozen";
  return html`<div class="source-choice">
    <label>复用源码<select name="sourceMode">
      ${base.source.mode==="frozen" && option("frozen","使用原始冻结快照",base.mode)}
      ${option("current","读取当前项目文件",base.mode)}
    </select></label>
    <div>${base.template && html`<p class="micro recipe-origin">起始模板 · <strong>${base.template}</strong></p>`}
    <span class="micro">来源快照 ${hash(base.source.snapshot)}</span>
    <p class="micro">${locked?"文件集合锁定，预览时再次验证原始内容。":"预览时将与原快照比较，展示源码变化。"}</p></div>
  </div>`;
}

/** @param {Plan} p */
export function variantTag(p) {
  const v=p.variant;
  if (!v) return html``;
  return html`<span class="variant-tag">变体 ${short(v.group,6)} · ${v.index}/${v.count}
    · 第 ${v.position} 项
    ${p.settings && html`<code>${JSON.stringify(p.settings.argv[v.position-1])}</code>`}
  </span>`;
}
