/** Exercise report screening and a separate replication draft against a disposable controller and real Chromium.
 * node tools/check-screening.mjs --source
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-screening.mjs --require-wheel
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {existsSync,mkdtempSync,readFileSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

import {browserOptions} from "./controller-releases.mjs";
const {source,schema,older}=browserOptions(17);
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
assert(!shots || (isAbsolute(shots) && existsSync(shots)));
const base=mkdtempSync(join(tmpdir(),"lm-screening-"));
const home=join(base,"筛选 & 复验");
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
let hold,release;
function step(label) {
  stage=label;
  console.log("Report screening · %s at %d ms",stage,Date.now()-since);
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

const find=selector=>page.locator(selector);
async function width() {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
    [...document.querySelectorAll("dialog[open] .dialog-body, #local-screening .table-wrap, #screen-form")]
      .every(e=>e.scrollWidth<=e.clientWidth+1)));
}
async function capture(name,focus) {
  await width();
  if (!shots) return;
  await page.waitForFunction(()=>getComputedStyle(document.getElementById("notice")).opacity==="0");
  if (focus) await find(focus).evaluate(element=>element.scrollIntoView({block:"start"}));
  else await page.evaluate(()=>window.scrollTo(0,0));
  await page.screenshot({path:join(shots,"screening-"+name+".png"),animations:"disabled",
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
  page.setDefaultTimeout(25000);
  page.on("pageerror",()=>issues.push("page"));
  page.on("dialog",async d=>{issues.push("dialog");await d.dismiss();});
  await page.context().route("**/*",async route=>{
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
      if (name==="report-screen" && hold) {
        const resume=new Promise(resolve=>{release=resolve;});
        hold();
        hold=undefined;
        await resume;
      }
    }
    return route.continue();
  });
  await page.goto(pathToFileURL(join(home,launcher)).href,{waitUntil:"commit"});
  await ready();
  assert(!page.url().includes("pair="));
}

const requests=name=>actions.filter(a=>a.name===name).map(a=>a.args);

const tasks=()=>cli("tasks","--limit","50").items;
const plans=()=>cli("plans","--limit","50").items;
const cursor=()=>cli("events","--latest").next;
const delay=ms=>new Promise(done=>setTimeout(done,ms));
function enqueue(p) {
  const target=["--plan",p.id,"--digest",p.digest];
  cli("approve",...target);
  return cli("enqueue",...target).tasks;
}

async function complete(list) {
  const until=Date.now()+90000;
  while (true) {
    const selected=tasks().filter(t=>list.some(item=>item.id===t.id));
    assert.equal(selected.length,list.length);
    if (selected.every(t=>t.state==="SUCCEEDED")) return;
    assert(selected.every(t=>["QUEUED","RUNNING","SUCCEEDED"].includes(t.state)));
    assert(Date.now()<until,"Synthetic CPU timeout");
    await delay(250);
  }
}

async function setup() {
  step("freeze real CPU runs, a continuation and a cancelled task");
  const project=cli("register","--name","学习率复验").project;
  const grid=(epochs,seeds,rates)=>enqueue(cli("draft","--project",project.id,
    "--epochs",String(epochs),"--seeds",...seeds.map(String),"--rates",...rates.map(String)).plan);
  cli("pause");
  const [cancelled]=grid(2,[31],[201]);
  assert.equal(cli("cancel","--task",cancelled.id).task.state,"CANCELLED");
  cli("resume");
  const parents=grid(1,[31,86],[50]);
  const main=grid(2,[11,17,23],[50,201,203]);
  const single=grid(3,[51],[50,201]);
  await complete([...parents,...main,...single]);
  const parent=parents.find(t=>t.seed===31);
  const continuation=enqueue(cli("continuation","--task",parent.id,"--epochs","2").plan);
  await complete(continuation);
  const save=list=>cli("report-save","--tasks",...list.map(t=>t.id)).report;
  const none=save(main.filter(t=>(t.rate===50 && t.seed===11) || (t.rate===201 && t.seed===17)));
  const report=save([...parents,...main,...single,...continuation,cancelled]);
  assert.equal(report.total,15);
  return {none,report,project};
}

const pane=()=>find("#local-screening");
const field=name=>find('#screen-form [name="'+name+'"]');
const action=name=>pane().locator('[data-action="screen"][data-value="'+name+'"]');
const rank=()=>pane().getByRole("button",{name:"计算排名",exact:true});
const selected=()=>find('.screen-ranks [data-selected="true"]').evaluateAll(rows=>rows.map(row=>Number(row.dataset.rate)));
const result=()=>find("#screen-output");
const original=report=>cli("report","--report",report.id);
const compare=(report,epochs,metric,top,seeds)=>cli("report-screen","--report",report.id,
  "--epochs",String(epochs),"--metric",metric,"--top",String(top),
  ...(seeds?["--seeds",...seeds.map(String)]:[])).screen;

async function openReport(report) {
  if (await find("#menu-open").isVisible()) await find("#menu-open").click();
  await find('nav a[href="#reports"]').click();
  const item=find('li[data-report="'+report.id+'"]');
  await item.waitFor();
  await ready();
  await item.getByRole("link",{name:"查看报告"}).click();
  await pane().waitFor();
  await ready();
  assert.equal(await result().innerText(),"");
  assert.equal(await field("seeds").inputValue(),"");
  assert.equal(await find("#local-paired").count(),1);
  assert.equal(await find("#share-report").count(),1);
  await width();
}

async function preview(report,epochs,metric="val_loss",top=1,seeds=undefined) {
  await field("epochs").selectOption(String(epochs));
  await field("metric").selectOption(metric);
  await field("top").selectOption(String(top));
  await field("seeds").fill(seeds?seeds.join("， "):"");
  const before=requests("report-screen").length;
  await field("seeds").press("Enter");
  await ready();
  assert.equal(requests("report-screen").length,before+1);
  assert.deepEqual(requests("report-screen").at(-1),{report:report.id,epochs,metric,top,...(seeds?{seeds}:{})});
  const s=compare(report,epochs,metric,top,seeds);
  assert.equal(await page.evaluate(()=>document.activeElement.id),"screen-result");
  assert.equal(await result().locator(".screen-ranks tbody tr").count(),s.groups.length);
  assert.deepEqual(await selected(),s.groups.filter(g=>g.selected).map(g=>g.rate));
  assert.equal(await result().locator(".screen-seed").count(),s.seeds.length);
  assert.equal(await result().locator(".screen-seed li").count(),s.groups.length*s.seeds.length);
  assert.equal(await action("draft").count(),s.proposal?1:0);
  if (s.blocker) assert.equal(await result().locator("[data-blocker]").getAttribute("data-blocker"),s.blocker);
  for (const w of s.warnings) assert.equal(await result().locator('[data-warning="'+w+'"]').count(),1);
  for (const key of ["report_sha256","input_sha256","source","runtime","evidence"]) {
    if (s[key]) assert.equal(await result().locator('[data-value="'+s[key]+'"]').count(),1);
  }
  assert((await find("#screen-result").innerText()).includes(metric==="val_loss"?"越低越好":"越高越好"));
  await width();
  return s;
}

async function download(s) {
  const [file]=await Promise.all([page.waitForEvent("download"),action("download").click()]);
  assert.equal(file.suggestedFilename(),"labmoor-screening-"+s.evidence.slice(0,16)+".json");
  assert.deepEqual(JSON.parse(readFileSync(await file.path(),"utf8")),s);
  await file.delete();
  await ready();
}
async function previewCases({none,report}) {
  step("read-only selection, missing seeds and frozen evidence");
  await openReport(none);
  assert.equal((await preview(none,2)).n,0);
  assert.equal(await result().locator('[data-warning="NO_PAIRS"]').count(),1);
  assert.equal(await result().locator('[data-blocker="SCREEN_SEEDS"]').count(),1);
  await openReport(report);
  assert.equal(await field("epochs").inputValue(),"2");
  const s=await preview(report,2);
  assert.equal(s.blocker,"SCREEN_NEW_SEEDS");
  assert.deepEqual(s.used_seeds,[11,17,23]);
  assert.equal(s.missing,1);
  assert.equal(s.ignored,4);
  assert.equal(s.n,3);
  assert.equal(s.groups.length,3);
  assert(s.groups[0].mean<s.groups[1].mean);
  await action("seeds").click();
  assert.equal(await page.evaluate(()=>document.activeElement.id),"screen-seeds");
  await result().locator(".screen-values summary").click();
  const row=result().locator('[data-seed="31"]');
  for (const reason of ["CANCELLED","ABSENT","CONTINUATION"]) {
    assert(await row.locator('[title="'+reason+'"]').isVisible());
  }
  await result().locator("details:last-of-type summary").click();
  await download(s);
  await capture("evidence","#screen-result");
  assert.equal((await preview(report,1)).blocker,"SCREEN_GROUPS");
  const single=await preview(report,3);
  assert.equal(single.blocker,"SCREEN_SEEDS");
  assert(single.groups.every(g=>g.rank===null && !g.selected && g.stdev===null));
  assert.equal((await preview(report,2,"f1",1,[86])).blocker,"SCREEN_REUSED");
  assert.equal((await preview(report,2,"uar",3,[1,2,3,4,5,6])).blocker,"SCREEN_GRID");
  assert.equal(requests("draft").length,0);
}

function delayNextRead() {
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(new Error("Missing preview")),15000);
    hold=()=>{clearTimeout(timer);resolve();};
  });
}
async function changedInput(report) {
  step("block invalid seeds and discard a delayed response after an edit");
  for (const [seeds,code,reads] of [["1.2","INVALID_SEED_LIST",0],["9,9","INVALID_GRID",1]]) {
    const before=requests("report-screen").length;
    await field("seeds").fill(seeds);
    await rank().click();
    await ready();
    assert((await result().getByRole("alert").innerText()).includes(code));
    assert.equal(requests("report-screen").length,before+reads);
    assert.equal(await action("draft").count(),0);
  }
  await preview(report,2,"val_loss",1,[5]);
  assert(await action("draft").isVisible());
  await field("metric").selectOption("accuracy");
  assert.equal(await result().innerText(),"");
  const waiting=delayNextRead();
  await rank().click();
  await waiting;
  try {
    await field("seeds").fill("0,999999");
  } finally {
    release();
  }
  await ready();
  assert.equal(await result().innerText(),"");
  await preview(report,2,"val_loss",1,[5]);
  await action("draft").click();
  await find("#acknowledge").check();
  const checking=delayNextRead();
  await find("#dialog-approve").click();
  await checking;
  try {
    await field("top").selectOption("2");
  } finally {
    release();
  }
  await ready();
  assert.equal(await result().innerText(),"");
  assert.equal(requests("draft").length,0);
}

async function confirmation({project,report},baseline) {
  step("retained ties, keyboard confirmation, 390px and one exact draft");
  const s=await preview(report,2,"accuracy",1,[999999,0]);
  assert.equal(s.blocker,null);
  assert.deepEqual(s.groups.map(g=>g.rank),[1,1,3]);
  assert(s.warnings.includes("TIED_CUTOFF"));
  assert.deepEqual(s.proposal,{project:project.id,epochs:2,seeds:[999999,0],rates:[201,203],priority:5});
  await download(s);
  await capture("desktop","#local-screening");
  await page.setViewportSize(mobile);
  await capture("mobile","#local-screening");
  await find("#menu-open").click();
  await find('.nav-foot [data-action="theme"]').click();
  await page.keyboard.press("Escape");
  assert.equal(await find("html").getAttribute("data-theme"),"dark");
  await capture("dark-mobile","#screen-result");
  await find("#menu-open").click();
  await find('.nav-foot [data-action="theme"]').click();
  await page.keyboard.press("Escape");
  await result().locator(".screen-values summary").click();
  await width();
  await capture("seeds-mobile",".screen-values");
  await action("draft").press("Enter");
  await find("dialog[open]").waitFor();
  assert(await find("#dialog-approve").isDisabled());
  assert.equal(await find("#dialog .confirm-digest").innerText(),s.evidence);
  const body=await find("#dialog").innerText();
  for (const text of [project.id,project.name,"0.201、0.203","999999、0","4 项","独立草稿","不保存报告"]) {
    assert(body.includes(text));
  }
  await capture("confirm-mobile");
  assert(await find(".dialog-body").evaluate(el=>el.scrollHeight<=el.clientHeight+1));
  await page.keyboard.press("Escape");
  await ready();
  assert.equal(requests("draft").length,0);
  assert.deepEqual(plans(),baseline.plans);
  assert.deepEqual(tasks(),baseline.tasks);
  assert.equal(cursor(),baseline.cursor);
  const reads=requests("report-screen").length;
  await action("draft").click();
  await find("#acknowledge").press("Space");
  await find("#dialog-approve").press("Enter");
  await page.getByRole("heading",{level:1,name:"草稿与审批",exact:true}).waitFor();
  await ready();
  assert.equal(requests("report-screen").length,reads+1);
  assert.equal(requests("draft").length,1);
  const {request,...args}=requests("draft")[0];
  assert.match(request,/^[a-f0-9]{32}$/);
  assert.deepEqual(args,s.proposal);
  const after=plans();
  assert.equal(after.length,baseline.plans.length+1);
  const [plan,...rest]=after;
  assert.deepEqual(rest,baseline.plans);
  assert.equal(plan.state,"DRAFT");
  assert.equal(plan.review.status,"DRAFT");
  assert.equal(plan.after,null);
  assert(!plan.template && !plan.continuation && !plan.report);
  for (const [key,value] of Object.entries(s.proposal)) assert.deepEqual(plan[key],value);
  assert.equal(await find("li[data-plan]").count(),1);
  assert(await find('li[data-plan="'+plan.id+'"]').isVisible());
  assert.equal(cursor(),baseline.cursor+1);
  assert.deepEqual(tasks(),baseline.tasks);
  assert.deepEqual(original(report),baseline.archive);
  for (const name of ["approve","enqueue","grant","review-request"]) assert.equal(requests(name).length,0);
  await width();
}

async function main() {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  if (older.length) assert.equal(service.version,"0.1.0."+older[0].slice(2));
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  const fixtures=await setup();
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  await pair();
  const baseline={archive:original(fixtures.report),tasks:tasks(),plans:plans(),cursor:cursor()};
  await previewCases(fixtures);
  await changedInput(fixtures.report);
  await confirmation(fixtures,baseline);
  assert.deepEqual(issues,[]);
  await page.close();
  stop();
  console.log("Verified 15 CPU task records, 2 frozen reports, 4 metrics, ties, exclusions, 390px and one unapproved draft.");
}
try {
  await main();
} catch (error) {
  console.error("Screening failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-screening\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  release?.();
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-screening-")) {
    rmSync(base,{recursive:true});
  }
}
