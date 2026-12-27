// The service owns budgets, approvals, rankings and progression. This page never dispatches a round.
import {control,LocalError} from "./api.js";
import {button,byId,empty,hash,html,icon,link,mount,note,option,pairRow,short,stamp,time,zone} from "./common.js";
import {open} from "./dialogs.js";
import {input,projectName,raceDisclosure} from "./planner.js";

export const errors={
  UNKNOWN_RACE:"未找到这份分轮搜索，请从原项目重新选择。",
  RACE_DAMAGED:"搜索记录与预算或轮次不符，请保留原控制根并核对台账。",
  RACE_REVIEW_REQUIRED:"输入、预算或轮次已变化，请刷新原记录再核对。",
  RACE_CLOSED:"这份搜索已结束，请刷新查询最终状态。",
  RACE_EXPIRED:"授权已过期，请回到原项目重新核对搜索记录。",
  RACE_LIMIT:"本控制根最多有四份进行中的搜索，请先核对现有记录。"
};
/** @param {LocalHealth} info */
export const supported=info=>info.role==="operator" && [8010,8011].includes(info.schema ?? 0) &&
  Array.isArray(info.features) && info.features.includes("local-race-1");
/** @param {LocalHealth} info */
export const observing=info=>supported(info) && info.schema===8011 && !!info.features?.includes("race-observer-1");

const metrics={val_loss:"验证损失",accuracy:"准确率",f1:"F1",uar:"UAR"};
const states={ACTIVE:"进行中",CLOSED:"已手动关闭",EXPIRED:"授权已过期",RETIRED:"恢复后已停用",
  INPUT_CHANGED:"输入已变化",TARGET_MET:"达到目标",COMPLETE:"完成全部轮次",TIED:"晋级线并列",INCOMPLETE:"结果不完整"};
const tasks={QUEUED:"排队中",RUNNING:"运行中",CANCEL_REQUESTED:"已请求取消",CANCELLED:"已取消",
  SUCCEEDED:"成功",FAILED:"失败",BLOCKED:"阻塞",INTERRUPTED:"已中断"};
const outcomes={WAIT:"等待该轮其余结果",INCOMPLETE:"已有失败、阻塞、取消或中断，无法排名或晋级",
  TARGET_MET:"最佳组达到目标",COMPLETE:"最后一轮完成",TIED:"晋级线并列，停止后续分轮",PROMOTE:"符合晋级条件"};
const rules="每轮使用同一组种子和相同的训练验证划分，全部从头训练。按等权均值比较，比较前不四舍五入。并列同名次，后一名跳过。";
const boundary="非末轮保留一半学习率，向上取整。晋级线并列时停止，不拆分并列组或追加预算。";
const duration="批准后 300 秒内可为后续轮次入队，不能续期。关闭浏览器后仍可能自动推进。到期或手动关闭都不会取消已入队的任务。";

/** @type {RaceSummary[]} */
let entries=[];
/** @type {RaceDetail|null} */
let current=null;
/** @type {RacePreview|null} */
let reviewed=null;
/** @type {Map<string,{race:string;request:string;digest:string}>} */
const unresolved=new Map();
// A lost grant response must never lock the controls for stopping this search.
/** @type {Map<string,string>} */
const pendingGrants=new Map();
/** @param {string} key */
export const grantPending=key=>pendingGrants.has(key);
/** @param {string} project */
const defaults=project=>({project,seeds:"7, 11",rates:"0.025, 0.1",epochs:"2, 5",metric:"val_loss",target:""});
let draft=defaults("");
let revision=0;

export function clear() {
  revision++;
  reviewed=null;
  document.getElementById("race-output")?.replaceChildren();
}

export const active=()=>!!current && (current.state==="ACTIVE" || current.rounds.some(r=>r.finished<r.total));
/** @param {string} id @param {string} plan */
export const hasPlan=(id,plan)=>current?.id===id && current.plans.includes(plan);

/** @param {string} s */
const id=s=>typeof s==="string" && /^[a-f0-9]{32}$/.test(s);
/** @param {string} s */
const sha=s=>typeof s==="string" && /^[a-f0-9]{64}$/.test(s);
/** @param {LocalGrant} grant */
export const validGrant=grant=>grant?.role==="race" && id(grant.id) && id(grant.project) &&
  typeof grant.expires==="string" && Number.isFinite(Date.parse(grant.expires)) &&
  (grant.revoked===null || (typeof grant.revoked==="string" && Number.isFinite(Date.parse(grant.revoked)))) &&
  Object.keys(grant).sort().join(",")==="expires,id,project,revoked,role,search" &&
  !!grant.search && id(grant.search.race) && sha(grant.search.digest) &&
  Object.keys(grant.search).sort().join(",")==="digest,race";
/** @param {number} value @param {number} lo @param {number} [hi] */
const integer=(value,lo,hi=Number.MAX_SAFE_INTEGER)=>Number.isSafeInteger(value) && lo<=value && value<=hi;
/** @param {number[]} a @param {number[]} b */
const equal=(a,b)=>Array.isArray(a) && a.length===b.length && a.every((v,i)=>v===b[i]);
/** @param {number[]} values @param {number} size @param {number} min @param {number} max */
const ordered=(values,size,min,max)=>Array.isArray(values) && values.length>=2 && values.length<=size &&
  values.every((v,i)=>integer(v,min,max) && (i===0 || values[i-1]<v));
/** @param {unknown} valid */
function check(valid) {
  if (!valid) throw new LocalError("RACE_DAMAGED");
}

/** @param {ScreenMetric} metric @param {MaybeNumber} target */
const goal=(metric,target)=>typeof metric==="string" && Object.hasOwn(metrics,metric) &&
  (target===null || integer(target,0,metric==="val_loss"?1000000:1000));
/** @param {RaceInput} a @param {RaceInput} b */
const same=(a,b)=>a.project===b.project && a.metric===b.metric && a.target===b.target &&
  equal(a.seeds,b.seeds) && equal(a.rates,b.rates) && equal(a.epochs,b.epochs);

/** @param {RacePreview} p */
function budget(p) {
  const input=p?.input;
  check(p?.format==="local-race-1" && id(p.controller) && sha(p.source) && sha(p.runtime) && sha(p.digest) &&
    input && id(input.project) && goal(input.metric,input.target) && ordered(input.seeds,8,0,999999) &&
    ordered(input.rates,4,1,1000) && ordered(input.epochs,3,1,200) &&
    p.direction===(input.metric==="val_loss"?"minimize":"maximize") && p.priority===5 && p.seconds===300 &&
    Array.isArray(p.stages) && p.stages.length===input.epochs.length &&
    integer(p.max_trials,1,28) && integer(p.max_work,1,5600));
  let trials=0,work=0,count=input.rates.length;
  for (const [i,s] of p.stages.entries()) {
    check(s.index===i+1 && s.epochs===input.epochs[i] && s.trials===count*input.seeds.length &&
      s.trials<=16 && s.work===s.epochs*s.trials &&
      (i+1===p.stages.length?s.keep===0:count>1 && s.keep===Math.ceil(count/2)));
    count=s.keep;
    trials+=s.trials;
    work+=s.work;
  }
  check(trials===p.max_trials && work===p.max_work);
}

/** @param {RaceReceipt} r @param {string} project */
function receipt(r,project) {
  check(r && id(r.id) && r.project===project && id(project) && sha(r.digest) &&
    typeof r.state==="string" && Object.hasOwn(states,r.state) && integer(r.revision,1) &&
    Array.isArray(r.plans) && integer(r.plans.length,1,3) && r.plans.every(id) &&
    new Set(r.plans).size===r.plans.length && Number.isFinite(Date.parse(r.expires)));
}

/** @param {RaceSummary} r @param {string} project */
function summary(r,project) {
  receipt(r,project);
  check(goal(r.metric,r.target) && integer(r.max_trials,1,28) && integer(r.max_work,1,5600) &&
    Number.isFinite(Date.parse(r.created)) && Date.parse(r.expires)-Date.parse(r.created)===300000);
}

/** @param {RaceDetail} race @param {string} key */
function validate(race,key) {
  const p=race.preview;
  budget(p);
  summary(race,p.input.project);
  check(race.id===key && p.digest===race.digest && p.input.metric===race.metric &&
    p.input.target===race.target && p.max_trials===race.max_trials && p.max_work===race.max_work &&
    Array.isArray(race.rounds) && race.rounds.length===race.plans.length && race.rounds.length<=p.stages.length);
  const seen=new Set();
  let trials=0,work=0;
  for (const [i,r] of race.rounds.entries()) {
    const stage=p.stages[i],d=r.decision;
    check(r.index===stage.index && r.epochs===stage.epochs && r.plan===race.plans[i] && sha(r.digest) &&
      equal(r.seeds,p.input.seeds) && equal(r.rates,i?race.rounds[i-1].decision.selected:p.input.rates) &&
      r.total===stage.trials && integer(r.finished,0,r.total) && integer(r.completed_epochs,0,stage.work) &&
      Array.isArray(r.trials) && r.trials.length===r.total && d && d.direction===p.direction &&
      typeof d.outcome==="string" && Object.hasOwn(outcomes,d.outcome) &&
      Array.isArray(d.groups) && d.groups.length===r.rates.length && Array.isArray(d.selected) &&
      (d.outcome==="PROMOTE"?d.selected.length===stage.keep && stage.keep>0 &&
        d.selected.every((v,j)=>r.rates.includes(v) && (!j || d.selected[j-1]<v)):d.selected.length===0));
    for (const [j,t] of r.trials.entries()) {
      check(id(t.id) && !seen.has(t.id) && t.rate===r.rates[j%r.rates.length] &&
        t.seed===r.seeds[Math.floor(j/r.rates.length)] && integer(t.epoch,0,r.epochs) &&
        typeof t.state==="string" && Object.hasOwn(tasks,t.state) &&
        (t.state==="SUCCEEDED"?Number.isFinite(t.value) && t.epoch===r.epochs:t.value===null));
      seen.add(t.id);
    }
    const complete=d.outcome!=="WAIT" && d.outcome!=="INCOMPLETE";
    for (const [j,g] of d.groups.entries()) {
      check(g.rate===r.rates[j] && integer(g.n,0,r.seeds.length) &&
        (complete?g.n===r.seeds.length && g.rank!==null && integer(g.rank,1,d.groups.length) &&
          Number.isFinite(g.mean) && Number.isFinite(g.stdev):g.mean===null && g.stdev===null && g.rank===null));
    }
    trials+=stage.trials;
    work+=stage.work;
  }
  check(race.used_trials===trials && race.used_work===work && race.remaining_trials===p.max_trials-trials &&
    race.remaining_work===p.max_work-work);
}

/** @param {LocalProject[]} projects @param {string} project @param {number} before */
export async function readList(projects,project,before) {
  current=null;
  entries=[];
  if (draft.project!==project) draft=defaults(project);
  if (!project || !projects.some(p=>p.id===project)) return null;
  const page=await control("races",{project,limit:10,...(before?{before}:{})});
  check(Array.isArray(page.items) && page.items.length<=10 &&
    (page.next===null || integer(page.next,1) && (!before || page.next<before)));
  for (const r of page.items) summary(r,project);
  check(new Set(page.items.map(r=>r.id)).size===page.items.length);
  entries=page.items;
  return page.next;
}

/** @param {string} key @param {LocalProject[]} projects */
export async function readDetail(key,projects) {
  current=null;
  try {
    const {race}=await control("race",{race:key});
    validate(race,key);
    check(projects.some(p=>p.id===race.project));
    current=race;
    return race.project;
  } catch (error) {
    if (error instanceof LocalError && error.code==="UNKNOWN_RACE") return "";
    throw error;
  }
}

/** @param {number} value */
const decimal=value=>String(value/1000);
/** @param {number[]} rates */
const rateText=rates=>rates.map(decimal).join("、");
/** @param {ScreenMetric} metric @param {MaybeNumber} target */
function threshold(metric,target) {
  const minimize=metric==="val_loss";
  return metrics[metric]+(target===null?(minimize?" · 越低越好":" · 越高越好"):
    (minimize?" ≤ ":" ≥ ")+decimal(target));
}

/** @param {RaceState} state */
function badge(state) {
  const tone=state==="ACTIVE"?"blue":state==="COMPLETE" || state==="TARGET_MET"?"good":
    state==="CLOSED" || state==="RETIRED"?"muted":"warn";
  return html`<span class="state ${tone}" title="${state}">${states[state]}</span>`;
}

/** @param {string} project */
function uncertain(project) {
  const ticket=unresolved.get(project);
  if (!ticket) return html``;
  return html`<section class="panel pad race-uncertain" role="alert">
    <h2>${ticket.race?"关闭":"批准"}结果待核对</h2>
    <p>未收到可核验的回执。请核对原项目的搜索、任务和事件，切勿重复提交。同一方案可以有多份记录。</p>
    <p>请求 ID <code>${ticket.request}</code></p><p>方案 SHA-256 <code>${ticket.digest}</code></p>
    <div class="actions">${ticket.race && link("race/"+ticket.race,"核对原搜索","search")}
      ${link("events","事件记录","log")}${button("race-checked","已人工核对","","small")}</div>
  </section>`;
}

/** @param {string} project */
export async function acknowledge(project) {
  if (!unresolved.has(project)) return false;
  if (!await open("清除待核对提示",note("只清除此标签页的提示，不会提交、关闭或取消任何任务。"),
    "清除提示","primary","我已核对原项目记录和事件，确认写入结果。")) return false;
  unresolved.delete(project);
  return true;
}

/** @param {ControllerMode} mode @param {boolean} [active] */
function modeHint(mode,active=false) {
  if (mode==="RUNNING") return null;
  if (active && mode==="PAUSED") return note("调度已暂停。恢复调度前不会启动排队任务或追加轮次，授权时间继续计算。","warn");
  return note(mode==="PAUSED"?"调度已暂停。批准仍会将首轮入队，恢复调度前不会执行或追加轮次，授权时间继续计算。":
    mode==="DRAINING"?"调度正在排空，不接受新搜索，也不会追加轮次。":"服务正在停止，暂不启动搜索。","warn");
}

/** @param {LocalHealth} info */
function editor(info) {
  const blocked=!["RUNNING","PAUSED"].includes(info.mode) || unresolved.has(draft.project);
  return html`<section class="panel pad race-editor">
    <header class="spread"><h2>新建学习率搜索</h2><span class="micro">本机 CPU · 内置分类器 · 合成数据</span></header>
    <p>${rules}${boundary}</p>
    ${modeHint(info.mode)}
    <form id="race-form" data-project="${draft.project}" autocomplete="off">
      <fieldset><legend>按升序填写，多个值用逗号分隔</legend>
        <div class="race-fields">
          <label>随机种子<input name="seeds" value="${draft.seeds}" required maxlength="90">
            <span class="sub">2–8 个，0–999999</span></label>
          <label>学习率<input name="rates" value="${draft.rates}" required maxlength="60">
            <span class="sub">2–4 档，0.001 至 1，最多三位小数</span></label>
          <label>各轮训练轮数<input name="epochs" value="${draft.epochs}" required maxlength="24">
            <span class="sub">2–3 轮，单项 1–200 个 epoch</span></label>
          <label>验证集指标<select name="metric">
            ${Object.entries(metrics).map(([k,v])=>option(k,v,draft.metric))}
          </select></label>
          <label>目标值 · 选填<input name="target" inputmode="decimal" maxlength="12"
            value="${draft.target}" aria-describedby="race-target-hint" placeholder="不设目标">
            <span class="sub" id="race-target-hint">${targetHint()}</span></label>
        </div>
        <p class="micro">首轮最多 16 项。只有两档学习率时限两轮。每轮全员成功后，最佳组均值达到目标即停止追加轮次。</p>
        <div id="race-input-alert" role="alert"></div>
        <div class="spread"><span class="micro">预览只读，不批准、不入队。</span>
          <button type="submit" class="btn primary" ${blocked?"disabled":""}>预览搜索预算</button>
        </div>
      </fieldset>
    </form>
    <div id="race-output"></div>
  </section>`;
}

function targetHint() {
  return draft.metric==="val_loss"?"损失 ≤ 目标，0–1000，最多三位小数":"比例 ≥ 目标，0–1，最多三位小数";
}

/** @param {LocalProject[]} projects @param {string} project @param {LocalHealth} info
 * @param {number} page @param {number|null} next */
export function list(projects,project,info,page,next) {
  if (!projects.length) return html`<section class="panel">
    ${empty("先登记本机合成项目","搜索只使用内置分类器，不接收程序、文件路径或外部命令。","search")}
    ${link("projects","登记项目","plus","btn center")}</section>`;
  const valid=projects.some(p=>p.id===project);
  return html`<div class="race">
    <div class="spread"><label class="local-filter">登记项目
      <select id="race-project" aria-label="选择搜索项目">
        ${(!valid || projects.length>1) && option("","选择一个项目",valid?project:"")}
        ${projects.map(p=>option(p.id,p.name+" · "+short(p.id,8),project))}
      </select></label>
      <div class="inline"><span class="micro">本控制根最多 4 份进行中的搜索 · 每项任务最多 120 秒</span>
        ${valid && entries.length>0 && button("race-history","最近搜索","list","small")}</div>
    </div>
    ${valid?html`${uncertain(project)}
      ${editor(info)}
      <section id="race-list" tabindex="-1" class="panel pad">
        <div class="spread"><h2>最近搜索</h2><span class="micro">${projectName(projects,project)} · 按创建时间倒序 · <span data-zone>${zone()}</span></span></div>
        ${entries.length?html`<ul class="race-history">
          ${entries.map(r=>html`<li data-race="${r.id}">
            <div><strong>${link("race/"+r.id,threshold(r.metric,r.target),"chart")}</strong>
              <span class="sub">${time(r.created,true)} · ${hash(r.id)}</span></div>
            <div>${badge(r.state)}<span class="sub">已入队 ${r.plans.length} 轮 · 上限 ${r.max_trials} 项 / ${r.max_work} 个 epoch</span></div>
            <div class="micro">授权截止 ${time(r.expires,true)}<span class="sub">方案 ${hash(r.digest)}</span></div>
            ${link("race/"+r.id,"查看详情","right","btn small")}
          </li>`)}
        </ul>`:empty("此页没有搜索记录","预览不会创建记录。批准后可在这里找回搜索、各轮任务与决策。","search")}
        <nav class="actions end local-pager" aria-label="搜索分页">
          ${button("previous","上一页","back","small","",page===1)}
          <span class="micro">第 ${page} 页</span>${button("next","下一页","right","small","",next===null)}
        </nav>
      </section>`:note(project?"找不到原项目，请重新选择。":"请选择一个登记项目，查看分轮记录或预览新搜索。")}
  </div>`;
}

/** @param {RacePreview} p @param {LocalProject[]} projects */
function specification(p,projects) {
  const spec=p.input;
  return html`<div class="race-spec">
    <p><strong>${projectName(projects,spec.project)}</strong> · ${threshold(spec.metric,spec.target)}
      ${spec.target===null?" · 未设目标":" · 达标后停止追加"}</p>
    <p>种子 ${spec.seeds.join("、")} · 初始学习率 ${rateText(spec.rates)} · 优先级 ${p.priority}</p>
    <ol class="race-stages">${p.stages.map(s=>html`<li>
      <span class="micro">第 ${s.index} 轮</span><strong>${s.trials} 项 × ${s.epochs} 个 epoch</strong>
      <span>${s.work} 个 epoch · ${s.keep?"最多晋级 "+s.keep+" 档":"最后一轮"}</span>
    </li>`)}</ol>
    <p class="race-total"><strong>累计上限 ${p.max_trials} 项任务 · ${p.max_work} 个训练轮次（epoch）</strong></p>
    <p>${duration}</p>
    <details><summary>核对控制器、程序与审批摘要</summary>
      <dl class="facts">${[["项目",spec.project],["控制器",p.controller],["内置程序",p.source],
        ["运行环境",p.runtime],["方案 SHA-256",p.digest]].map(([label,value])=>html`
          <div><dt>${label}</dt><dd><code>${value}</code></dd></div>`)}
      </dl>
    </details>
  </div>`;
}

/** @param {HTMLFormElement} form */
function fields(form) {
  const data=new FormData(form);
  return {project:draft.project,seeds:String(data.get("seeds")),rates:String(data.get("rates")),
    epochs:String(data.get("epochs")),metric:String(data.get("metric")),target:String(data.get("target"))};
}

/** @param {HTMLFormElement} form */
const currentForm=form=>form.isConnected && form.dataset.project===draft.project &&
  location.hash==="#races/"+draft.project;

/** @param {HTMLFormElement} form */
export function edit(form) {
  if (!currentForm(form)) return;
  clear();
  draft=fields(form);
  byId("race-target-hint").textContent=targetHint();
  byId("race-input-alert").replaceChildren();
}

/** @param {string} text */
function thousandths(text) {
  const match=/^(0|[1-9]\d*)(?:\.(\d{1,3}))?$/.exec(text);
  return match?Number(match[1])*1000+Number((match[2] || "").padEnd(3,"0")):NaN;
}

/** @param {ReturnType<typeof fields>} values @returns {RaceInput|string} */
function parse(values) {
  /** @param {string} text */
  const split=text=>text.trim().split(/\s*[,，]\s*|\s+/);
  /** @param {string} text */
  const whole=text=>/^\d+$/.test(text)?Number(text):NaN;
  const seeds=split(values.seeds).map(whole),rates=split(values.rates).map(thousandths);
  const epochs=split(values.epochs).map(whole),metric=/** @type {ScreenMetric} */(values.metric);
  const target=values.target.trim()?thousandths(values.target.trim()):null;
  if (!ordered(seeds,8,0,999999)) return "请按升序填写 2–8 个不同的整数种子，范围 0–999999。";
  if (!ordered(rates,4,1,1000)) return "请按升序填写 2–4 档不同学习率，范围 0.001 至 1，最多三位小数。";
  if (rates.length*seeds.length>16) return "种子与学习率的组合不能超过 16 项，请减少首轮组合。";
  if (!ordered(epochs,3,1,200)) return "请按升序填写每轮的训练总轮数，需 2–3 个不同的整数，范围 1–200。";
  if (rates.length===2 && epochs.length>2) return "初始只有两档学习率，最多进行两轮搜索。";
  if (!goal(metric,target)) return "请核对验证指标与目标值。"+targetHint()+"。";
  return {project:values.project,seeds,rates,epochs,metric,target};
}

/** @param {number} version @param {RaceInput} input @param {HTMLFormElement} form */
function fresh(version,input,form) {
  if (revision!==version || !currentForm(form) || unresolved.has(input.project) || draft.project!==input.project) return false;
  const now=parse(fields(form));
  return typeof now!=="string" && same(input,now);
}

/** @param {HTMLFormElement} form @param {LocalProject[]} projects @param {string} project @param {LocalHealth} info */
export async function preview(form,projects,project,info) {
  if (!currentForm(form)) return;
  edit(form);
  const input=parse(draft);
  if (typeof input==="string") {
    mount(byId("race-input-alert"),note(input,"bad"));
    return;
  }
  const version=revision;
  if (input.project!==project || !fresh(version,input,form)) return;
  const {preview:p}=await control("race-preview",input);
  if (!fresh(version,input,form)) return;
  budget(p);
  check(p.controller===info.controller && p.source===projects.find(item=>item.id===project)?.source && same(p.input,input));
  reviewed={...p,input};
  mount(byId("race-output"),html`<section id="race-review" tabindex="-1" aria-labelledby="race-review-title">
    <div class="spread"><h3 id="race-review-title">预算预览</h3><span class="state blue">尚未批准</span></div>
    ${specification(p,projects)}
    <div class="actions end">${button("race-start","核对并批准","check","primary")}</div>
  </section>`);
  byId("race-review").focus();
  byId("race-review").scrollIntoView({block:"nearest"});
}

/** @param {string} project @param {string} request @param {string} digest @param {RaceDetail|null} prior
 * @param {() => Promise<{race:RaceReceipt}>} send */
async function write(project,request,digest,prior,send) {
  unresolved.set(project,{race:prior?.id ?? "",request,digest});
  try {
    const result=await send();
    const r=result?.race;
    receipt(r,project);
    check(r.digest===digest && (prior?r.id===prior.id && r.state==="CLOSED" && r.revision>prior.revision &&
      r.expires===prior.expires && r.plans.length===prior.plans.length && r.plans.every((plan,i)=>plan===prior.plans[i]):
      r.state==="ACTIVE" && r.plans.length===1));
    unresolved.delete(project);
    return r;
  } catch (error) {
    if (error instanceof LocalError && !["CONNECTION_LOST","LOCAL_IO","LOCAL_ERROR","RACE_DAMAGED"].includes(error.code)) {
      unresolved.delete(project);
    }
    throw error;
  }
}

/** @param {LocalProject[]} projects @param {string} project @param {() => string} once */
export async function start(projects,project,once) {
  const p=reviewed,version=revision,form=byId("race-form");
  if (!p || p.input.project!==project || !(form instanceof HTMLFormElement) || !fresh(version,p.input,form)) {
    clear();
    return null;
  }
  const ok=await open("批准分轮搜索",html`
    <p>仅在本机 CPU 上使用内置分类器和合成数据。首轮立即入队，后续轮次由控制器按批准的条件自动追加。</p>
    ${specification(p,projects)}
    <p>${rules}${boundary}每轮全员成功后检查目标。每项最多运行 120 秒。</p>`,
    "批准并启动","primary","我已核对项目、目标和累计预算，同意在 300 秒内按上述条件自动入队。");
  if (!ok || !fresh(version,p.input,form)) return null;
  clear();
  const request=once(),fieldset=form.querySelector("fieldset");
  if (fieldset) fieldset.disabled=true;
  try {
    return await write(project,request,p.digest,null,()=>control("race-start",{...p.input,reviewed:p.digest,request}));
  } finally {
    if (fieldset) fieldset.disabled=false;
  }
}

/** @param {LocalProject[]} projects @param {string} key @param {() => string} once */
export async function close(projects,key,once) {
  const r=current,version=revision;
  if (!r || r.id!==key || location.hash!=="#race/"+key || r.state!=="ACTIVE" || unresolved.has(r.project)) return null;
  const ok=await open("停止后续分轮",html`
    <p><strong>${projectName(projects,r.project)}</strong> · ${threshold(r.metric,r.target)}</p>
    <p>搜索 <code>${r.id}</code> · 版本 ${r.revision}</p>
    <p>已入队 ${r.plans.length} 轮，共 ${r.used_trials} 项任务。关闭后无法恢复自动晋级。</p>
    ${note("此操作不会取消已入队和运行中的任务。如需取消，请到任务详情逐项核对。","warn")}`,
    "停止后续分轮","danger","我确认只关闭这份搜索的后续分轮。");
  if (!ok || current!==r || revision!==version || location.hash!=="#race/"+key) return null;
  const request=once();
  return write(r.project,request,r.digest,r,()=>control("race-close",{request,race:key,revision:r.revision}));
}

/** @param {RaceDetail} r */
function observerPanel(r) {
  const pending=pendingGrants.get(r.id);
  const previous=document.getElementById("race-minutes");
  const minutes=previous instanceof HTMLInputElement && previous.form?.dataset.race===r.id &&
    previous.form.dataset.digest===r.digest?previous.value:"15";
  return html`<section class="panel pad race-access" aria-labelledby="race-access-title">
    <div>
      <div class="spread"><h2 id="race-access-title">限时观察这次搜索</h2>
        ${link("agents","Agent 授权","shield")}</div>
      <p>${raceDisclosure}</p>
      <dl>
        <div><dt>搜索 ID</dt><dd><code class="local-grant-id">${r.id}</code></dd></div>
        <div><dt>方案 SHA-256</dt><dd><code class="local-grant-id">${r.digest}</code></dd></div>
      </dl>
    </div>
    ${pending?html`<div class="race-grant-pending" role="alert">
      <strong>签发结果待核对</strong>
      <p>请在「Agent 授权」核对本次搜索的授权记录，勿重复签发。</p>
      <p>请求 ID <code class="local-grant-id">${pending}</code></p>
      ${button("race-grant-checked","已核对授权","","small",r.id)}
    </div>`:html`<form id="race-share" class="local-share-terms" autocomplete="off"
      data-race="${r.id}" data-digest="${r.digest}">
      <label>期限（分钟）
        <input type="number" id="race-minutes" name="minutes" required min="1" max="1440" step="1"
          value="${minutes}" aria-describedby="race-term">
      </label>
      <button class="btn" id="race-share-review" type="submit" ${unresolved.has(r.project)?"disabled":""}>
        ${icon("shield")}核对观察授权</button>
      <span class="micro" id="race-term">1–1440 分钟，重连不续期。观察期限与 300 秒晋级期限相互独立。</span>
    </form>`}
  </section>`;
}

/** @param {string} key */
export async function acknowledgeGrant(key) {
  const request=pendingGrants.get(key);
  if (!request || key!==current?.id || location.hash!=="#race/"+key) return false;
  if (!await open("清除签发提示",html`
    <p>搜索 <code class="local-grant-id">${key}</code></p>
    <p>只清除此标签页的提示，不会签发或撤销任何授权。</p>`,
    "清除提示","primary","我已核对本次搜索的授权列表和签发结果。") ||
    location.hash!=="#race/"+key || pendingGrants.get(key)!==request) return false;
  pendingGrants.delete(key);
  return true;
}

/** Bind the immutable search, never the number of rounds already started.
 * @param {string} key @param {HTMLFormElement} form @param {LocalProject[]} projects
 * @param {()=>string} once */
export async function share(key,form,projects,once) {
  const r=current,version=revision;
  if (!r || r.id!==key || grantPending(key) || unresolved.has(r.project)) return null;
  const term=input(form,"minutes"),minutes=Number(term);
  if (!integer(minutes,1,1440)) throw new LocalError("INVALID_REQUEST");
  const fresh=()=>r===current && version===revision && location.hash==="#race/"+key &&
    form.isConnected && form.dataset.race===key && form.dataset.digest===r.digest && input(form,"minutes")===term;
  if (!fresh()) return null;
  const ok=await open("核对单次搜索观察授权",html`
    <p>${raceDisclosure}同一方案再次启动的搜索不在授权范围内。</p>
    <dl class="facts watch-scope">
      ${pairRow("登记项目",projectName(projects,r.project))}
      ${pairRow("登记 ID",html`<code class="local-grant-id">${r.project}</code>`)}
      ${pairRow("限定搜索",html`<code class="local-grant-id">${r.id}</code>`)}
      ${pairRow("批准时间",stamp(r.created,true)+" "+zone())}
      ${pairRow("唯一指标",threshold(r.metric,r.target)+(r.target===null?" · 未设目标":""))}
      ${pairRow("最多公开",r.preview.stages.length+" 轮 · "+r.max_trials+" 项任务")}
      ${pairRow("观察时长",minutes+" 分钟，重连不续期")}
    </dl>
    <p>完整方案 SHA-256</p><pre class="code-block confirm-digest">${r.digest}</pre>
    <p>Agent 使用独立的搜索引用。项目名称、原始标识、方案摘要、日志和其他指标不公开。
      不能启动或停止搜索、调整任务或延长 300 秒晋级期限。搜索结束后仍可在授权期内读取。</p>
    ${note("撤销不影响搜索。已披露的数据无法收回，同一系统账号下没有强隔离。使用外部模型前请核对数据去向。","warn")}`,
    "签发观察授权","primary","我已核对具体搜索、已有和后续轮次的披露范围与有效期。");
  if (!ok || !fresh()) return null;
  const request=once();
  try {
    const {grant}=await control("grant",{request,role:"race",project:r.project,race:key,digest:r.digest,seconds:minutes*60});
    if (!validGrant(grant) || grant.revoked!==null || grant.project!==r.project ||
        grant.search?.race!==key || grant.search.digest!==r.digest) throw new LocalError("GRANT_CHANGED");
    return grant;
  } catch (error) {
    if (!(error instanceof LocalError) || ["CONNECTION_LOST","LOCAL_IO","LOCAL_ERROR","GRANT_CHANGED",
      "GRANT_ROLLBACK_UNCONFIRMED","GRANT_WRITE_INCOMPLETE"].includes(error.code)) pendingGrants.set(key,request);
    throw error;
  }
}

/** @param {RaceRound} round @param {ScreenMetric} metric @param {boolean} entered */
function evidence(round,metric,entered) {
  const d=round.decision;
  return html`<section class="panel pad race-round" data-round="${round.index}" data-decision="${d.outcome}">
    <div class="spread">
      <h2>第 ${round.index} 轮 · 每项 ${round.epochs} 个 epoch</h2>
      ${button("race-plan","原计划","flask","small",round.plan)}
    </div>
    <p class="micro">已结束 ${round.finished} / ${round.total} 项 · 已完成 ${round.completed_epochs} 个 epoch
      · 计划 ${hash(round.plan)} · 摘要 ${hash(round.digest)}</p>
    <p><strong>${outcomes[d.outcome]}</strong>
      ${d.selected.length>0 && html` · 学习率 ${rateText(d.selected)}
        ${entered?" · 下一轮已入队":" · 下一轮尚未入队"}`}</p>
    <table class="race-table" aria-label="第 ${round.index} 轮${metrics[metric]}分组">
      <thead><tr><th scope="col">学习率</th><th scope="col">成功种子数</th><th scope="col">均值</th>
        <th scope="col">样本标准差</th><th scope="col">名次</th></tr></thead>
      <tbody>${d.groups.map(g=>html`<tr>
        <th scope="row" data-label="学习率">${decimal(g.rate)}</th>
        <td data-label="成功种子数">${g.n} / ${round.seeds.length}</td>
        <td data-label="均值">${g.mean ?? "—"}</td>
        <td data-label="样本标准差">${g.stdev ?? "—"}</td>
        <td data-label="名次">${g.rank ?? "—"}</td>
      </tr>`)}</tbody>
    </table>
    <details id="race-trials-${round.index}">
      <summary id="race-summary-${round.index}">按种子查看 ${round.total} 项任务 · ${metrics[metric]}</summary>
      <table class="race-table" aria-label="第 ${round.index} 轮各项任务">
        <thead><tr><th scope="col">任务详情</th><th scope="col">种子</th><th scope="col">学习率</th>
          <th scope="col">状态</th><th scope="col">已完成 epoch</th><th scope="col">${metrics[metric]}</th></tr></thead>
        <tbody>${round.trials.map(t=>html`<tr>
          <th scope="row" data-label="任务详情"><a class="text-link" id="race-task-${t.id}"
            href="#task/${t.id}" aria-label="种子 ${t.seed}、学习率 ${decimal(t.rate)} 的任务 ${t.id}">${short(t.id,10)}</a></th>
          <td data-label="种子">${t.seed}</td><td data-label="学习率">${decimal(t.rate)}</td>
          <td data-label="状态">${tasks[t.state]}</td><td data-label="已完成 epoch">${t.epoch} / ${round.epochs}</td>
          <td data-label="${metrics[metric]}">${t.value ?? "—"}</td>
        </tr>`)}</tbody>
      </table>
    </details>
  </section>`;
}

/** @param {LocalProject[]} projects @param {LocalHealth} info */
export function detail(projects,info) {
  const r=current;
  if (!r) return note(errors.UNKNOWN_RACE,"bad");
  const live=r.state==="ACTIVE";
  return html`<div class="race" data-race="${r.id}" data-state="${r.state}">
    ${uncertain(r.project)}
    <section class="panel pad race-progress">
      <div class="spread"><div class="inline"><h2>${projectName(projects,r.project)} · ${threshold(r.metric,r.target)}</h2>
        ${badge(r.state)}</div>
        ${live && button("race-close","停止后续分轮","stop","danger small","",unresolved.has(r.project))}
      </div>
      <p class="micro">本机 CPU · 合成数据 · 搜索 ${hash(r.id)} · 版本 ${r.revision}</p>
      <dl class="race-stages">
        <div><dt>已入队 · 按上限计</dt><dd>${r.used_trials} 项 · ${r.used_work} 个 epoch</dd></div>
        <div><dt>未入队预算</dt><dd>${r.remaining_trials} 项 · ${r.remaining_work} 个 epoch</dd></div>
        <div><dt>批准的累计上限</dt><dd>${r.max_trials} 项 · ${r.max_work} 个 epoch</dd></div>
      </dl>
      <p>批准于 ${time(r.created,true)} · ${observing(info)?"晋级截止":"授权截止"} ${time(r.expires,true)}
        · <span data-zone>${zone()}</span></p>
      <p>${live?"仅运行模式可追加轮次。队满时等待，300 秒授权不可续期。":"已停止追加轮次，未入队预算不再使用。"}
        到期或关闭搜索不会取消已入队任务。</p>
      ${live && modeHint(info.mode,true)}
      <details id="race-original"><summary id="race-original-title">复核原方案与预算 · ${short(r.digest)}</summary>
        ${specification(r.preview,projects)}
        <p>${rules}${boundary}每轮全员成功后，最佳组均值达到目标即停止追加。</p>
      </details>
    </section>
    ${observing(info) && observerPanel(r)}
    <p class="micro">按最新轮次排列。仅全员成功时排名，横线表示尚无可用结果。
      本机验证集仅用于搜索示例，无法推断统计显著性、测试集表现或实际模型的最佳学习率。</p>
    ${r.rounds.slice().reverse().map(round=>evidence(round,r.metric,round.index<r.rounds.length))}
  </div>`;
}
