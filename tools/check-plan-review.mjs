/** Review, close and consume individual plans against a disposable controller and real Chromium.
 * node tools/check-plan-review.mjs --source [--expiry] [--dev15]
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-plan-review.mjs --require-wheel
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {existsSync,mkdtempSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

const source=process.argv[2]==="--source";
const options=process.argv.slice(3);
const expiry=options.includes("--expiry");
const older=options.includes("--dev15");
assert(options.length===Number(expiry)+Number(older) && (source || process.argv[2]==="--require-wheel"));
const schema=older?8007:8008;
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
const base=mkdtempSync(join(tmpdir(),"lm-plan-review-"));
const home=join(base,"审阅 & 决定");
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,
  TEMP:base,TMP:base,TMPDIR:base,LC_ALL:"C.UTF-8"});
const entry=source?["-c","import sys;sys.path.insert(0,sys.argv.pop(1));"+
  "from labmoor.cli import main;sys.exit(main())",root]:["-m","labmoor"];
const desktop={width:1440,height:985},mobile={width:390,height:844};
let started=false,opening=false,browser,page,stage="preflight";
const since=Date.now();
const issues=[],actions=[];
function step(label) {
  stage=label;
  console.log("Plan review · %s at %d ms",stage,Date.now()-since);
}
function run(args) {
  const result=spawnSync(python,["-I","-B","-X","utf8",...args],{
    cwd:base,env,windowsHide:true,timeout:60000,encoding:"utf8",stdio:["ignore","pipe","pipe"]
  });
  assert.equal(result.status,0);
  return JSON.parse(result.stdout);
}
function cli(...args) {
  const result=run([...entry,"controller","--home",home,...args]);
  assert.equal(result.ok,true);
  return result;
}
function identity() {
  return run(["-c",`
import json,sys
from pathlib import Path
from importlib import metadata
source=sys.argv[1]
if source: sys.path.insert(0,source)
import labmoor
from labmoor import capabilities
from labmoor.controller import identity,SCHEMA
file=Path(labmoor.__file__).resolve()
assert sys.flags.isolated and sys.flags.dont_write_bytecode and SCHEMA==${schema}
if source:
    assert capabilities.edition()=="development" and file==(Path(source)/"labmoor"/"__init__.py").resolve()
else:
    dist=metadata.distribution("labmoor")
    assert capabilities.edition()=="candidate" and dist.version==labmoor.__version__ and dist.read_text("WHEEL")
    assert file==Path(dist.locate_file("labmoor/__init__.py")).resolve()
    assert file.is_relative_to(Path(sys.prefix).resolve())
print(json.dumps(dict(version=labmoor.__version__,build=identity.build())))
`,source?root:""]);
}
function start() {
  opening=true;
  const service=cli("start");
  started=true;
  opening=false;
  assert.equal(service.service,"ONLINE");
  assert.equal(service.schema,schema);
  return service;
}
function stop() {
  assert.equal(cli("stop").service,"STOPPED");
  started=false;
}
const action=name=>page.locator('[data-action="'+name+'"]:visible').first().click();
const find=selector=>page.locator(selector);
async function width() {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
    [...document.querySelectorAll("dialog[open] .dialog-body")].every(e=>e.scrollWidth<=e.clientWidth+1)));
}
async function capture(name,focus) {
  await width();
  if (!shots) return;
  await page.waitForFunction(()=>getComputedStyle(document.getElementById("notice")).opacity==="0");
  if (focus) await find(focus).evaluate(element=>element.scrollIntoView({block:"start"}));
  else await page.evaluate(()=>window.scrollTo(0,0));
  await page.screenshot({path:join(shots,"local-review-"+name+".png"),animations:"disabled",
    fullPage:false});
}
async function ready() {
  await find("#shell:not([aria-busy]) .local-workspace").waitFor();
  assert.equal(await find("#local-warning:not(:empty)").count(),0);
  assert.deepEqual(issues,[]);
}
async function pair() {
  const {launcher}=cli("open","--no-browser");
  assert.match(launcher,/^research\/sessions\/open-[a-f0-9]{16}\.html$/);
  page=await browser.newPage({viewport:desktop,locale:"zh-CN"});
  page.setDefaultTimeout(18000);
  page.on("pageerror",()=>issues.push("page"));
  page.on("dialog",async d=>{issues.push("dialog");await d.dismiss();});
  await page.context().route("**/*",route=>{
    const req=route.request();
    const {protocol,hostname,pathname}=new URL(req.url());
    if (protocol==="file:" || protocol==="blob:") return route.continue();
    if (protocol!=="http:" || hostname!=="127.0.0.1") {
      issues.push("off-loopback");
      return route.abort();
    }
    if (pathname==="/v1/action") {
      const {action:name,args}=req.postDataJSON();
      actions.push({name,args});
    }
    return route.continue();
  });
  await page.goto(pathToFileURL(join(home,launcher)).href,{waitUntil:"commit"});
  await ready();
  assert(!page.url().includes("pair="));
}

const requests=name=>actions.filter(a=>a.name===name).map(a=>a.args);
const row=id=>find('li[data-plan="'+id+'"]');
const records=()=>cli("plans","--limit","50").items;
const cursor=()=>cli("events","--latest").next;
async function nav(key,title) {
  if (await find("#menu-open").isVisible()) await action("menu");
  await find('nav a[href="#'+key+'"]').click();
  await page.getByRole("heading",{level:1,name:title,exact:true}).waitFor();
  await ready();
  await width();
}

const latest=id=>cli("plans","--plan",id).items[0];
const target=p=>["--plan",p.id,"--digest",p.digest,"--revision",String(p.review.revision)];
const button=(id,name)=>row(id).locator('[data-action="'+name+'"]');
const state=id=>row(id).locator("[data-review-status]").getAttribute("data-review-status");
const current=()=>find(".local-plans [data-plan]").evaluateAll(list=>list.map(item=>item.dataset.plan));
const allPlans=()=>nav("plans","草稿与审批");

function verifyRequest(action,p,extra={}) {
  const {request,...args}=requests(action).at(-1);
  assert.match(request,/^[a-f0-9]{32}$/);
  assert.deepEqual(args,{plan:p.id,digest:p.digest,revision:p.review.revision,...extra});
}
async function select(name,value) {
  await find("#"+name).selectOption(value);
  await ready();
  assert.equal(await find("#"+name).inputValue(),value);
}
async function search(id) {
  await find("#review-search input").fill(id);
  await find("#review-search input").press("Enter");
  await ready();
  assert.equal(requests("plans").at(-1).plan,id || undefined);
  await width();
}
async function begin(p,name="inspect-plan") {
  await button(p.id,name).click();
  await find("dialog[open]").waitFor();
  assert.equal(await find("dialog[open] .confirm-digest").innerText(),p.digest);
  assert((await find("dialog[open]").innerText()).includes("#"+p.review.revision));
  await width();
}
async function change(p,name,choice) {
  await begin(p,name);
  assert(await find("#dialog-approve").isDisabled());
  await find("#acknowledge").check();
  assert(await find("#dialog-approve").isDisabled());
  await find("#review-choice").selectOption(choice);
  assert(await find("#dialog-approve").isEnabled());
  if (name==="review-close") {
    assert((await find("#dialog").innerText()).includes("不可撤销"));
    assert((await find("#dialog").innerText()).includes("另行撤销"));
  }
}
async function accept(ack=true) {
  if (ack) {
    assert(await find("#dialog-approve").isDisabled());
    await find("#acknowledge").check();
  }
  await find("#dialog-approve").click();
}
async function dismiss() {
  await find("#dialog-close").click();
  await ready();
}
async function conflict(p,code,status) {
  await find("dialog[open] #dialog-title").filter({hasText:"计划状态已变化"}).waitFor();
  const words=await find("dialog[open]").innerText();
  assert(words.includes(code) && words.includes(p.id));
  assert.equal(await state(p.id),status);
  if (status==="CONSUMED") assert(words.includes("任务中心"));
  await capture(code.toLowerCase());
  await dismiss();
  assert.equal(await state(p.id),status);
}
async function approve(p) {
  await begin(p);
  await accept();
  await ready();
  verifyRequest("approve",p);
  const approved=latest(p.id);
  assert.equal(approved.review.status,"APPROVED");
  assert.equal(await state(p.id),"APPROVED");
  assert(approved.review.revision>p.review.revision);
  return approved;
}
function make() {
  step("two projects, paused real scheduler, review filters before pagination");
  assert.equal(cli("pause").mode,"PAUSED");
  const a=cli("register","--name","分类主试验").project;
  const b=cli("register","--name","另一项登记").project;
  const draft=(project,seed)=>cli("draft","--project",project.id,"--seeds",String(seed),
    "--rates","50","--epochs","4","--priority","7").plan;
  const oldest=draft(a,7);
  draft(b,19);
  for (let i=0;i<12;i++) draft(a,111+i);
  const all=records();
  assert.equal(all.length,14);
  const local=all.filter(p=>p.project===a.id);
  assert.equal(oldest.id,local.at(-1).id);
  return {a,b,local};
}
async function requested({a,b,local}) {
  const p=local.at(-1);
  await pair();
  await allPlans();
  assert.equal(await find("#review-state option").count(),8);
  await select("local-project",a.id);
  await select("review-state","DRAFT");
  assert.deepEqual(await current(),local.slice(0,12).map(p=>p.id));
  await action("next");
  await ready();
  assert.deepEqual(await current(),[p.id]);
  const query=requests("plans").at(-1);
  assert(query.before>0 && query.review_state==="DRAFT" && query.project===a.id);
  await search(p.id);
  assert(!requests("plans").at(-1).before);
  await select("local-project",b.id);
  assert.deepEqual(await current(),[]);
  await select("local-project",a.id);
  const before=cursor();
  await change(p,"review-request","BASELINE");
  await capture("request");
  await dismiss();
  assert.equal(requests("review-request").length,0);
  assert.equal(cursor(),before);
  await change(p,"review-request","BASELINE");
  await accept(false);
  await ready();
  verifyRequest("review-request",p,{intent:"BASELINE"});
  assert.equal(requests("plans").at(-1).plan,p.id);
  const sent=latest(p.id);
  assert.equal(sent.review.intent,"BASELINE");
  assert.equal(sent.review.status,"REQUESTED");
  assert.equal(sent.state,"DRAFT");
  assert.equal(await state(p.id),"REQUESTED");
  assert.equal(await button(p.id,"review-request").count(),0);
  assert.equal(cli("tasks").items.length,0);
  await nav("home","总览");
  await action("review-inbox");
  await ready();
  assert.equal(await find("#review-state").inputValue(),"REQUESTED");
  assert.deepEqual(await current(),[p.id]);
  await capture("inbox");
  step("cancel before irreversible decline, close and copy as an independent draft");
  await change(sent,"review-close","PARAMETERS");
  await capture("decline");
  await dismiss();
  assert.equal(requests("review-close").length,0);
  assert.deepEqual(latest(p.id),sent);
  await change(sent,"review-close","PARAMETERS");
  await accept(false);
  await ready();
  verifyRequest("review-close",sent,{decision:"DECLINE",reason:"PARAMETERS"});
  const closed=latest(p.id);
  assert.equal(closed.review.status,"DECLINED");
  assert.equal(closed.review.reason,"PARAMETERS");
  assert.equal(closed.review.intent,"BASELINE");
  assert.equal(await state(p.id),"DECLINED");
  assert.equal(await button(p.id,"review-close").count(),0);
  await begin(closed);
  assert.equal(await find("#dialog-approve").count(),0);
  assert((await find("#dialog").innerText()).includes("参数需要调整"));
  await dismiss();
  await button(p.id,"clone").click();
  await find("#local-grid").waitFor();
  await ready();
  assert.equal(await find('#local-grid input[name="seeds"]').inputValue(),"7");
  assert.equal(await find('#local-grid input[name="priority"]').inputValue(),"7");
  await find("#local-grid button[type=submit]").click();
  await find("#review-state").waitFor();
  await ready();
  const copy=records()[0];
  assert.notEqual(copy.id,p.id);
  assert.equal(copy.review.status,"DRAFT");
  assert.equal(copy.review.intent,null);
  assert.deepEqual(latest(p.id),closed);
  return copy;
}

async function staleReview(p) {
  step("CLI requests review while GUI displays an older approval decision");
  await begin(p);
  cli("review-request",...target(p),"--intent","REPLICATION");
  await accept();
  await conflict(p,"REVIEW_CHANGED","REQUESTED");
  verifyRequest("approve",p);
  assert.equal(requests("approve").length,1);
  const sent=latest(p.id);
  assert.equal(sent.review.intent,"REPLICATION");
  assert.equal(sent.review.status,"REQUESTED");
  const approved=await approve(sent);
  await begin(approved,"permit-plan");
  await accept();
  await find("#grant-list").waitFor();
  await ready();
  verifyRequest("grant",approved,{project:p.project,role:"submit",seconds:300,approved_until:approved.expires});
  const grant=cli("grants").grants[0];
  assert.equal(grant.role,"submit");
  assert.equal(grant.permit.approval,approved.review.revision);
  await action("theme");
  await page.setViewportSize(mobile);
  await allPlans();
  await select("review-state","APPROVED");
  assert.deepEqual(await current(),[p.id]);
  await capture("approved-mobile");
  await change(approved,"review-close","CAPACITY");
  await capture("withdraw-mobile");
  await accept(false);
  await ready();
  verifyRequest("review-close",approved,{decision:"WITHDRAW",reason:"CAPACITY"});
  assert.equal(await state(p.id),"WITHDRAWN");
  assert.equal(await button(p.id,"permit-plan").count(),0);
  assert.deepEqual(cli("grants").grants[0],grant);
  assert.equal(cli("tasks").items.length,0);
  const withdrawn=latest(p.id);
  assert.equal(withdrawn.expires,null);
  assert.equal(withdrawn.review.reason,"CAPACITY");
  await capture("withdrawn-mobile");
  await begin(withdrawn);
  assert.equal(await find("#dialog-approve").count(),0);
  await dismiss();
  await action("review-clear");
  await ready();
  assert.equal(await find("#review-search input").inputValue(),"");
  assert.equal(await find("#review-state").inputValue(),"");
  await capture("list-mobile");
}
async function races({local}) {
  step("GUI withdrawal loses to CLI enqueue and GUI enqueue loses to CLI withdrawal");
  const first=await approve(local[0]);
  await change(first,"review-close","DUPLICATE");
  const task=cli("enqueue",...target(first)).tasks[0];
  assert.equal(task.state,"QUEUED");
  await accept(false);
  await conflict(first,"ALREADY_CONSUMED","CONSUMED");
  verifyRequest("review-close",first,{decision:"WITHDRAW",reason:"DUPLICATE"});
  assert.equal(await button(first.id,"review-close").count(),0);
  assert.equal(cli("tasks").items.length,1);
  await search(local[1].id);
  const second=await approve(local[1]);
  await begin(second);
  cli("review-close",...target(second),"--decision","WITHDRAW","--reason","SCOPE");
  await accept();
  await conflict(second,"REVIEW_CLOSED","WITHDRAWN");
  verifyRequest("enqueue",second);
  assert.equal(cli("tasks").items.length,1);
  assert.equal(requests("enqueue").length,1);
  await search(local[2].id);
  const third=await approve(local[2]);
  await begin(third);
  await accept();
  await page.getByRole("heading",{level:1,name:"任务中心",exact:true}).waitFor();
  await ready();
  verifyRequest("enqueue",third);
  const tasks=cli("tasks").items;
  assert.equal(tasks.length,2);
  assert(tasks.every(t=>t.state==="QUEUED"));
  assert(tasks.some(t=>t.plan===third.id) && tasks.some(t=>t.plan===first.id));
  assert.equal(requests("cancel").length,0);
  assert.equal(requests("revoke").length,0);
  return tasks;
}
async function reopened(files,tasks) {
  step("same root restart, fresh pair, terminal states, events and no replay");
  const {local}=files;
  const remaining=local[3];
  cli("review-request",...target(remaining),"--intent","FOLLOW_UP");
  const before=records();
  await page.close();
  stop();
  start();
  await pair();
  await allPlans();
  for (const s of ["REQUESTED","APPROVED","EXPIRED","CONSUMED","DECLINED","WITHDRAWN","DRAFT"]) {
    await select("review-state",s);
    const expected=before.filter(p=>p.review.status===s).map(p=>p.id);
    assert.deepEqual(await current(),expected);
    if (s==="WITHDRAWN") await capture("reopened");
  }
  assert.deepEqual(records(),before);
  assert.deepEqual(cli("tasks").items,tasks);
  assert.equal(requests("enqueue").length,2);
  assert.equal(requests("review-request").length,1);
  assert.equal(requests("review-close").length,3);
  await nav("events","事件记录");
  const events=await find("main").innerText();
  assert(events.includes("REVIEW_REQUESTED") && events.includes("已送审"));
  assert(events.includes("APPROVAL_WITHDRAWN") && events.includes("已撤回批准"));
  await nav("measurements","指标文件");
  await nav("reports","历史报告");
  await nav("settings","服务与诊断");
  await action("diagnostics");
  await find("dialog[open] #diagnostic-data").waitFor({state:"attached"});
  const dialog=await find("dialog").innerText();
  assert(dialog.includes("单份报告授权") && dialog.includes("待审 / 批准过期") && dialog.includes("已拒绝 / 已撤回批准"));
  const {queue}=JSON.parse(await find("#diagnostic-data").textContent()).diagnostics;
  const count=state=>before.filter(p=>p.review.status===state).length;
  assert.equal(queue.requested_reviews,count("REQUESTED"));
  assert.equal(queue.expired_approvals,count("EXPIRED"));
  assert.equal(queue.plans.DRAFT,count("DRAFT")+count("REQUESTED"));
  for (const s of ["DECLINED","WITHDRAWN","CONSUMED"]) assert.equal(queue.plans[s],count(s));
  await dismiss();
  assert.deepEqual(issues,[]);
}
async function expiresInDialog(files,tasks) {
  step("real approval lifetime, open confirmation cannot enqueue when expired");
  const draft=cli("draft","--project",files.a.id,"--seeds","191","--rates","50","--epochs","4").plan;
  const initial=latest(draft.id);
  await allPlans();
  if (await find("#review-state").inputValue()) await select("review-state","");
  await search(draft.id);
  const approved=await approve(initial);
  const until=Date.parse(approved.expires);
  const left=until-Date.now();
  assert(left>240000 && left<=300000);
  const writes=requests("enqueue").length;
  await begin(approved);
  await find("#acknowledge").check();
  assert(await find("#dialog-approve").isEnabled());
  await page.waitForFunction(()=>{
    const button=document.querySelector("#dialog-approve");
    return button.disabled && button.textContent.includes("已过期");
  },null,{timeout:left+30000,polling:500});
  assert(Date.now()>=until);
  await capture("expired-confirmation");
  await dismiss();
  await select("review-state","EXPIRED");
  assert.deepEqual(await current(),[approved.id]);
  const expired=latest(approved.id);
  assert.equal(expired.review.status,"EXPIRED");
  assert.equal(expired.review.revision,approved.review.revision);
  assert.equal(await state(approved.id),"EXPIRED");
  assert.equal(await button(approved.id,"permit-plan").count(),0);
  await capture("expired");
  await begin(expired);
  assert((await find("#dialog-title").innerText()).includes("重新审阅"));
  await accept();
  await ready();
  verifyRequest("approve",expired);
  const renewed=latest(approved.id);
  assert.equal(renewed.review.status,"APPROVED");
  assert(renewed.review.revision>approved.review.revision && Date.parse(renewed.expires)>until);
  await select("review-state","");
  await search(approved.id);
  await change(renewed,"review-close","CAPACITY");
  await accept(false);
  await ready();
  assert.equal(latest(approved.id).review.status,"WITHDRAWN");
  assert.equal(requests("enqueue").length,writes);
  assert.deepEqual(cli("tasks").items,tasks);
  assert.deepEqual(issues,[]);
  console.log("Verified 300-second expiry, explicit renewal with new revision and withdrawal.");
}
async function main() {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  const files=make();
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  const copy=await requested(files);
  await staleReview(copy);
  const tasks=await races(files);
  await reopened(files,tasks);
  if (expiry) await expiresInDialog(files,tasks);
  await page.close();
  stop();
  console.log("Verified GUI/CLI decisions for the initial 15 plans, 2 queued tasks, 3 stale decisions and same-root restart.");
}
try {
  await main();
} catch (error) {
  console.error("Plan review failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-plan-review\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-plan-review-")) {
    rmSync(base,{recursive:true});
  }
}
