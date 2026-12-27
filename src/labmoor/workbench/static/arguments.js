import {call,LocalError} from "./api.js";
import {button,byId,hash,html,mount,note} from "./common.js";
import {digest} from "./measurements.js";

const status={
  LEXICAL:"已找到直接声明",PARTIAL:"只识别了部分声明",SOURCE_LIMIT:"超过本机分析上限",
  UNSUPPORTED:"无法识别单个 argparse 解析器",MULTIPLE_PARSERS:"发现多个解析器",
  DUPLICATE_DECLARATION:"找到重名声明"
};
const reasons={
  MATCH:"有独立值",UNDECLARED:"未能匹配声明",REPEATED:"同一选项重复出现",INLINE:"值和选项写在一起",
  CUSTOM:"需要人工核对声明",SWITCH:"开关无独立值",MISSING_VALUE:"缺少独立值",
  CHECK_INTEGER:"需要整数",CHECK_REAL:"需要有限数值",CHECK_TYPE:"类型与常用写法不符",
  CHECK_UNIT:"请检查重复轴的整数格式或范围",OUTSIDE_MATRIX:"原值超出矩阵范围"
};
const roles={rate:"学习率",batch:"批大小",seed:"随机种子",fold:"交叉验证折",other:"其他"};
const kinds={integer:"整数",real:"实数",text:"文本",flag:"开关",custom:"自定义",unknown:"未识别"};
const sha=/^[0-9a-f]{64}$/;
/** @type {WeakMap<HTMLElement,{base:Plan,items:ArgumentHint[]}>} */
const reviews=new WeakMap();

export function panel() {
  return html`<section class="panel pad argument-panel">
    <div class="spread"><div><h2>训练参数</h2>
      <p class="micro">只读冻结入口中的 argparse 声明，不运行项目。可按建议填入位置，候选值由你填写。</p></div>
      ${button("argument-review","核对训练参数","list","small")}
    </div>
    <div id="argument-result" tabindex="-1" aria-live="polite"></div>
  </section>`;
}

/** @param {unknown} ok */
function check(ok) {
  if (!ok) throw new LocalError("REVIEW_REQUIRED");
}

/** @param {number} n */
const line=n=>Number.isSafeInteger(n) && n>0 && n<=98304;

/** @param {TrainingArgs} result @param {Plan} base @param {string[]} argv */
async function verify(result,base,argv) {
  check(result?.format==="research-arguments-1" && result.plan===base.id && result.confirm===base.confirm &&
    result.snapshot===base.snapshot && sha.test(result.entry) && sha.test(result.digest) &&
    Object.hasOwn(status,result.status) && Number.isInteger(result.declarations) &&
    result.declarations>=0 && result.declarations<=128 && Array.isArray(result.missing) &&
    result.missing.length<=result.declarations && result.missing.every(line) &&
    Array.isArray(result.rows) && result.rows.length<=argv.length);
  const {digest:stamp,...body}=result;
  const canonical=JSON.stringify(body,(_,v)=>v && typeof v==="object" && !Array.isArray(v)?
    Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])):v);
  check(stamp===await digest(new TextEncoder().encode(canonical)));
  let last=0,remaining=argv.length;
  for (const item of result.rows) {
    check(item && Object.hasOwn(roles,item.role) && Object.hasOwn(kinds,item.kind) &&
      Object.hasOwn(reasons,item.code) && Number.isInteger(item.index) && item.index>last &&
      item.index<=argv.length && argv[item.index-1].startsWith("-") &&
      (item.line===null || line(item.line)) &&
      (item.value===null || item.value===item.index+1 && item.value<=argv.length));
    const unit=item.role==="seed" || item.role==="fold";
    check(item.code==="MATCH"?item.use===(unit?item.role:"parameter") && item.line!==null &&
      item.value!==null && (result.status==="LEXICAL" || result.status==="PARTIAL"):item.use===null);
    last=item.value ?? item.index;
    remaining-=item.value===null?1:2;
  }
  check(result.unmapped===remaining);
}

/** @param {ArgumentHint} item @param {string[]} argv */
function render(item,argv) {
  const {index,line,value,use}=item;
  const axis=use==="parameter"?"参数":use==="seed"?"种子":"折号";
  return html`<li class="argument-row">
    <div class="inline"><code>${argv[index-1]}</code>
      ${value!==null && html`<span>→ 位置 ${value}</span><code>${JSON.stringify(argv[value-1])}</code>`}
    </div>
    <span class="micro">${roles[item.role]} · ${kinds[item.kind]}${line?" · 第 "+line+" 行":""}</span>
    ${use?button("argument-apply","选作"+axis+" · "+value,"","small",String(index)):
      html`<span class="micro">${reasons[item.code]}</span>`}
  </li>`;
}

/** @param {Plan} base @param {HTMLElement} box */
export async function review(base,box) {
  reviews.delete(box);
  mount(box,html`<p>正在核对冻结入口…</p>`);
  const argv=base.settings?.argv || [];
  const result=await call("argument-review",{plan:base.id,confirm:base.confirm});
  await verify(result,base,argv);
  if (box.isConnected) reviews.set(box,{base,items:result.rows});
  return html`<div class="spread argument-head">
    <strong>${status[result.status]} · ${result.declarations} 条</strong><span class="micro">入口 ${hash(result.entry)}</span>
  </div>
    ${result.missing.length>0 && note("未匹配到必填项，请核对入口第 "+result.missing.join("、")+" 行。","warn")}
    ${result.rows.length>0 && html`<ul aria-label="训练选项与值位置">${result.rows.map(item=>render(item,argv))}</ul>`}
    <p class="micro">未归入选项或独立值的参数共 ${result.unmapped} 个。仅按声明和原值提示，请另行核对候选值、动态配置与输出目录。</p>
    <p id="argument-feedback" role="status"></p>`;
}

/** @param {Plan} base @param {string} index */
export function apply(base,index) {
  const current=reviews.get(byId("argument-result"));
  const item=current?.items.find(row=>String(row.index)===index);
  const form=byId("matrix-form");
  if (!current || current.base!==base || !item?.use || item.value===null ||
      !(form instanceof HTMLFormElement)) throw new LocalError("REVIEW_REQUIRED");
  const unit=item.use!=="parameter";
  const position=form.elements.namedItem(unit?"unit_position":"position");
  const axis=form.elements.namedItem("axis");
  if (!(position instanceof HTMLSelectElement) || !(axis instanceof HTMLSelectElement))
    throw new LocalError("REVIEW_REQUIRED");
  if (unit) axis.value=item.use;
  position.value=String(item.value);
  position.dispatchEvent(new Event("input",{bubbles:true}));
  byId("argument-feedback").textContent=(unit?axis.selectedOptions[0].text:"参数")+" 已选位置 "+item.value+"，请重新预览矩阵。";
}
