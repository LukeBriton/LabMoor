import {
  button, elapsed, empty, explain, hash, html, link, metricLabel, mib, note, pairRow, percent,
  placement, runState, runtimeLimit, short, time
} from "./common.js";
import {charts,latest} from "./charts.js";
import {chooseSource,source} from "./metrics.js";

/** @param {Dashboard} data @param {string[]} selected */
export function tray(data,selected) {
  if (!selected.length) return html``;
  return html`<div class="run-picks">
    <span class="micro">对比已选 · ${selected.length}/4</span>
    ${selected.map(run=>{
      const item=data.runs.find(r=>r.run===run);
      return button("unpick",(item?.project || "实验")+" · "+short(run,7),"close","small",run,false,"从对比中移除");
    })}
    ${button("reset-picks","全部移除","","subtle small")}
  </div>`;
}

/** @param {ScoreRow} row @param {number} index */
function delta(row,index) {
  if (!index || !row.deltas) return html``;
  const value=row.deltas[index];
  const plus=value>0?"+":"";
  return html`<span class="change">${plus}${row.rate?metricLabel(value*100)+" 个百分点":metricLabel(value)}</span>`;
}

/** @param {ScoreRow} row */
function score(row) {
  return html`<tr class="${row.same?"same":"different"}" data-field="${row.field}">
    <th scope="row">${row.field}</th>${row.values.map((v,i)=>html`<td>
      <span class="measure-value" title="${v ?? ""}">${row.rate?percent(v):metricLabel(v)}</span>${delta(row,i)}
    </td>`)}
  </tr>`;
}

/** @param {string} name @param {unknown[]} cells */
function line(name,cells) {
  const identical=cells.every(v=>JSON.stringify(v)===JSON.stringify(cells[0]));
  return html`<tr class="${identical?"same":"different"}"><th scope="row">${name}</th>
    ${cells.map((v,i)=>html`<td class="${i && JSON.stringify(v)!==JSON.stringify(cells[0])?"changed-cell":""}">${v ?? "—"}</td>`)}
  </tr>`;
}

/** @param {string} title @param {number} size */
function section(title,size) {
  return html`<tr class="compare-group"><th colspan="${size+1}">${title}</th></tr>`;
}

/** @param {string} code */
function warning(code) {
  if (code==="DIFFERENT_REGISTRATION") return "项目同名，但登记的目录或允许文件不同";
  if (code==="REGISTRATION_UNKNOWN") return "部分实验的项目登记无法核对";
  return explain(code);
}

/** @param {Dashboard} data @param {Detail} detail */
function registration(data,detail) {
  const key=detail.project_scope;
  if (!key) return "登记待核对";
  const group=data.project_groups.find(g=>g.project_scope===key);
  return html`<span class="sub">${group?group.current?"当前登记":"历史登记":"登记待核对"}</span>${hash(key)}`;
}

/** @param {Dashboard} data @param {Detail[]} details */
function configuration(data,details) {
  const length=Math.max(...details.map(d=>d.settings?.argv.length || 0));
  /** @type {[string,(d:Detail)=>unknown][]} */
  const fields=[
    ["实验组",d=>d.group],["原始放置",d=>placement(data,d.placement)],
    ["入口",d=>d.settings?.entry],["CPU / 内存",d=>d.cpu+" 核 · "+mib(d.memory_mib)],
    ["显存预算",d=>d.settings?.gpu_count?mib(d.settings.min_free_mib):"—"],
    ["时限",d=>runtimeLimit(d.seconds)],["启动导入",d=>d.settings?.imports.join(" · ") || "—"],
    ["环境",d=>d.environment || "系统 Python"],["环境指纹",d=>hash(d.environment_sha256)],
    ["Python",d=>d.runtime?.python],["PyTorch",d=>d.runtime?.torch],["CUDA",d=>d.runtime?.cuda],
    ["快照",d=>hash(d.snapshot)],["Git HEAD",d=>hash(d.git)],
    ["文件集合",d=>d.settings?html`<details><summary>${d.settings.files.length} 个文件</summary>
      ${d.settings.files.map(f=>html`<div><code>${f}</code></div>`)}</details>`:"受保护"],
    ["远端引用",d=>d.references.length?d.references.map(r=>html`<div>
      ${r.kind==="dataset"?"数据":"模型"} · ${r.name} ${hash(r.identity,8)}</div>`):"—"],
    ["输入摘要",d=>hash(d.input)],["变体组",d=>hash(d.variant?.group)],
    ["输出策略",d=>d.settings?[...d.settings.outputs,...d.settings.checkpoints].join(" · ") || "—":"受保护"],
    ["Attempt",d=>hash(d.attempt)],["观测时间",d=>time(d.observed_at,true)]
  ];
  return html`${length>0 && section("启动参数 · 按位置",details.length)}
    ${Array.from({length},(_,i)=>line("argv "+(i+1),details.map(d=>{
      const value=d.settings?.argv[i];
      return value===undefined?"—":html`<code>${JSON.stringify(value)}</code>`;
    })))}
    ${section("配置与来源",details.length)}
    ${fields.map(([label,get])=>line(label,details.map(get)))}`;
}

/** @param {Dashboard} data @param {Comparison|null} result @param {boolean} only */
export function comparison(data,result,only) {
  if (!result) return html`<div class="panel">${empty("选择 2–4 个实验",
      "从实验记录中勾选实验，即可并排查看同一指标、运行参数与来源。","compare")}
      ${link("runs","选择实验","list","btn center")}</div>`;
  const {experiments:details,comparison:summary}=result;
  const size=details.length;
  const scores=summary.rows.filter(s=>s.score);
  const other=summary.rows.filter(s=>!s.score);
  const invalid=scores.filter(row=>!row.units_known).map(row=>row.field);
  return html`<section class="comparison">
    <header class="section-heading"><div><h2>并排对比</h2>
      <span class="micro">${size} 项 · 首列为对照</span></div>
      <div class="actions"><label class="check"><input type="checkbox" id="only-different"
        ${only?"checked":""}>仅显示差异</label>${link("runs","调整选择","settings","btn small")}
        ${button("report","生成对比报告","source","small","",details.some(d=>!d.finished_at),
          details.every(d=>d.finished_at)?"按当前顺序和指标来源导出":"需要所有实验的终态回执")}</div>
    </header>
    ${summary.warnings.length?note("仅并列显示。"+summary.warnings.map(warning).join("，")+"。","warn"):
      note("分数下方为相对首列的算术差。引用身份和样本数相同也无法保证样本内容一致。")}
    ${invalid.length>0 && note("以下比例未明确为 0 至 1，按原值展示，不计算差值。"+invalid.join("、"),"warn")}
    <div class="panel table-wrap compare-wrap" role="region" aria-label="对比数值与配置" tabindex="0">
      <table class="compare"><thead><tr><th>记录项</th>
        ${details.map((d,i)=>html`<th scope="col">
          <div class="spread"><span>${d.project}</span>${i?button("baseline","设为对照","","subtle small",d.run):
            html`<span class="reference">对照</span>`}</div>
          ${link("detail/"+d.run,short(d.run))}</th>`)}
      </tr></thead><tbody>
        ${line("项目登记",details.map(d=>registration(data,d)))}
        <tr><th scope="row">快照文件</th>${details.map((d,i)=>html`<td>
          ${i===0?button("run-files","查看对照","list","small",d.run,!d.settings):
            button("compare-files","与首列核对","compare","small",d.run,
              !d.settings || !details[0].settings || d.project!==details[0].project ||
              !d.project_scope || d.project_scope!==details[0].project_scope,
              "只核对同一项目登记下的快照清单")}</td>`)}</tr>
        <tr><th scope="row">指标来源</th>${details.map(d=>html`<td>${source(d)}
          ${chooseSource(d)}</td>`)}</tr>
        ${line("状态",details.map(runState))}
        ${line("创建进程至退出",details.map(d=>elapsed(d.process_seconds,d.clock_reversed)))}
        ${line("入口放行至退出",details.map(d=>elapsed(d.entry_seconds,d.clock_reversed)))}
        ${line("划分",details.map(d=>latest(d).split || "未声明"))}
        ${line("结果摘要",details.map(d=>hash(d.metrics?.sha256)))}
        ${scores.length>0 && section("分数",size)}${scores.map(score)}
        ${other.length>0 && section("记录值",size)}${other.map(score)}
        ${configuration(data,details)}
      </tbody></table>
    </div>
    <dl class="facts compare-note">
      ${pairRow("快照",summary.snapshots_match?"相同":"有差异")}
      ${pairRow("环境指纹",details.every(d=>d.environment_sha256)?
        summary.environments_match?"相同":"有差异":"部分未提供")}
    </dl>
    <section class="section">${charts(details)}</section>
  </section>`;
}
