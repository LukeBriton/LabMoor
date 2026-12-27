/** Verify bounded learning-rate searches against a disposable controller and real Chromium.
 * node tools/check-racing.mjs --source
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-racing.mjs --require-wheel
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {randomBytes} from "node:crypto";
import {existsSync,mkdtempSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

import {browserOptions} from "./controller-releases.mjs";
const {source}=browserOptions(21);
const schema=8011;
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
const base=mkdtempSync(join(tmpdir(),"lm-racing-"));
const home=join(base,"分轮搜索 & 预算");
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
let intercept=null;
function step(label) {
  stage=label;
  console.log("Racing · %s at %d ms",stage,Date.now()-since);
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
const ready=async(selector=".local-workspace")=>{
  await find("#shell:not([aria-busy]) "+selector).first().waitFor();
  assert.equal(await find("#local-warning:not(:empty)").count(),0);
  assert.deepEqual(issues,[]);
};

async function pair() {
  const {launcher}=cli("open","--no-browser");
  assert.match(launcher,/^research\/sessions\/open-[a-f0-9]{16}\.html$/);
  const uri=pathToFileURL(join(home,launcher)).href;
  page=await browser.newPage({viewport:desktop,locale:"zh-CN"});
  page.setDefaultTimeout(20000);
  page.on("pageerror",()=>issues.push("page"));
  page.on("dialog",async d=>{ issues.push("dialog");await d.dismiss(); });
  await page.context().route("**/*",async route=>{
    const req=route.request();
    const {protocol,hostname,pathname}=new URL(req.url());
    if (req.url()===uri) return route.continue();
    if (protocol!=="http:" || hostname!=="127.0.0.1") {
      issues.push("off-loopback");
      return route.abort();
    }
    if (pathname==="/v1/action") {
      const {action,args}=req.postDataJSON();
      if (!["health","projects","tasks","plans","task","events",
            "races","race","race-preview","race-start","race-close"].includes(action)) {
        issues.push("unexpected-action");
        return route.abort();
      }
      actions.push({action,args});
      if (intercept?.action===action) {
        const next=intercept;
        intercept=null;
        return next.send(route,args);
      }
    }
    return route.continue();
  });
  await page.goto(uri,{waitUntil:"commit"});
  await ready();
  assert(!page.url().includes("pair="));
}

const field=name=>find('#race-form [name="'+name+'"]');
const submit=()=>find('#race-form [type="submit"]').click();
const requests=action=>actions.filter(a=>a.action===action).map(a=>a.args);
const action=name=>find('[data-action="'+name+'"]:visible').first();
const request=()=>randomBytes(16).toString("hex");
const races=project=>cli("races","--project",project,"--limit","25").items;
const race=id=>cli("race","--race",id).race;
const cursor=()=>cli("events","--latest").next;
const pause=ms=>new Promise(done=>setTimeout(done,ms));
const context=()=>new URL(page.url()).hash;
const listReady=()=>ready("#race-form");
const previewReady=()=>ready("#race-review");
const detailReady=(id,state)=>ready('.race[data-race="'+id+'"]'+(state?'[data-state="'+state+'"]':""));

function prepare() {
  step("pause a synthetic service and register two projects");
  assert.equal(cli("pause").mode,"PAUSED");
  const primary=cli("register","--name","多轮学习率").project.id;
  const second=cli("register","--name","备用方案").project.id;
  return {primary,second};
}

async function capture(name,focus) {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
    [...document.querySelectorAll(".race,.race .panel,.race-table,.race-spec,.race-stages,.dialog-body")]
      .every(e=>e.scrollWidth<=e.clientWidth+1)));
  if (!shots) return;
  if (focus) await find(focus).first().evaluate(el=>el.scrollIntoView({block:"start"}));
  else await page.evaluate(()=>window.scrollTo(0,0));
  await page.screenshot({path:join(shots,"race-"+name+".png"),animations:"disabled"});
}

function listRead(project) {
  return page.waitForResponse(response=>{
    if (new URL(response.url()).pathname!=="/v1/action") return false;
    const {action,args}=response.request().postDataJSON();
    return action==="races" && args.project===project;
  });
}
async function select(project) {
  const read=listRead(project);
  await find("#race-project").selectOption(project);
  await page.waitForURL("**/#races/"+project);
  await read;
  await listReady();
  assert.equal(await find("#race-project").inputValue(),project);
  assert.equal(requests("races").at(-1)?.project,project);
}

async function list(project) {
  await find('main a[href="#races/'+project+'"]').first().click();
  await listReady();
  assert.equal(context(),"#races/"+project);
}

async function form(metric="val_loss",target="",rates="0.025, 0.1",epochs="2, 5") {
  await field("seeds").fill("7, 11");
  await field("rates").fill(rates);
  await field("epochs").fill(epochs);
  await field("metric").selectOption(metric);
  await field("target").fill(target);
  assert.equal(await find("#race-review").count(),0);
}

async function review() {
  await field("target").press("Enter");
  await previewReady();
  assert.equal(await page.evaluate(()=>document.activeElement.id),"race-review");
}

async function consent(operation) {
  await action(operation).press("Enter");
  await find("#dialog[open]").waitFor();
  assert(await find("#dialog-approve").isDisabled());
  await find("#acknowledge").check();
  assert(await find("#dialog-approve").isEnabled());
}

async function approve() {
  await find("#dialog-approve").press("Enter");
  await find("#dialog[open]").waitFor({state:"detached"});
}

async function startRace(project) {
  const count=requests("race-start").length;
  await consent("race-start");
  assert.match(await find("#dialog").innerText(),/300 秒/);
  await approve();
  await ready('.race[data-state="ACTIVE"]');
  assert.equal(requests("race-start").length,count+1);
  const id=await find(".race").getAttribute("data-race");
  const item=race(id);
  assert.equal(item.project,project);
  const args=requests("race-start").at(-1);
  assert.match(args.request,/^[a-f0-9]{32}$/);
  assert.deepEqual(args,{...item.preview.input,request:args.request,reviewed:item.digest});
  assert.deepEqual(requests("race-preview").at(-1),item.preview.input);
  assert.equal(item.state,"ACTIVE");
  assert.equal(item.rounds.length,1);
  assert(item.rounds[0].trials.every(t=>t.state==="QUEUED"));
  assert.equal(item.rounds[0].decision.outcome,"WAIT");
  assert.equal(await find('.race [data-decision="WAIT"]').count(),1);
  assert.equal(await find(".race-table tbody tr").first().getByText("—",{exact:true}).count(),3);
  return item;
}

async function stalePreview(switchTo) {
  const read=switchTo?listRead(switchTo):null;
  let release;
  const hold=new Promise(done=>{release=done;});
  const waiting=page.waitForRequest(req=>new URL(req.url()).pathname==="/v1/action" &&
    req.postDataJSON().action==="race-preview");
  intercept={action:"race-preview",send:async route=>{
    await hold;
    return route.continue();
  }};
  try {
    await submit();
    await waiting;
    if (switchTo) await find("#race-project").selectOption(switchTo);
    else await field("target").fill("0.333");
  } finally {release();}
  await read;
  await listReady();
  if (switchTo) {
    assert.equal(context(),"#races/"+switchTo);
    assert.equal(requests("races").at(-1)?.project,switchTo);
  }
  assert.equal(await find("#race-review").count(),0);
  assert.equal(requests("race-start").length,0);
}

async function delayedProject(project) {
  let release;
  const hold=new Promise(done=>{release=done;});
  const pending=page.waitForRequest(req=>new URL(req.url()).pathname==="/v1/action" &&
    req.postDataJSON().action==="races" && req.postDataJSON().args.project===project);
  intercept={action:"races",send:async route=>{
    await hold;
    return route.continue();
  }};
  const switching=select(project);
  try {
    await pending;
    await field("target").fill("0.426");
  } finally {release();}
  await switching;
  assert.equal(await field("target").inputValue(),"");
  assert.equal(await find("#race-review").count(),0);
}

async function previews({primary,second}) {
  step("selected project, strict inputs, stale preview during edits or project changes");
  await find('a.nav-item[href="#new"]').click();
  await ready("#local-grid");
  await find('#local-grid select[name="project"]').selectOption(primary);
  await find('a.nav-item[href="#races"]').click();
  await listReady();
  assert.equal(context(),"#races/"+primary);
  assert.equal(await find("#race-project").inputValue(),primary);
  const before=cursor();
  await capture("list");
  for (const [name,value,expected] of [
    ["seeds","7, 7","种子"],["rates","0.1011, 0.2","学习率"],["epochs","2,2","训练总轮数"],
    ["epochs","2,3,4","两档"],["target","1e-3","目标值"]
  ]) {
    await form();
    await field(name).fill(value);
    await submit();
    await ready("#race-input-alert .bad");
    assert((await find("#race-input-alert").innerText()).includes(expected));
  }
  await form("accuracy","1.001");
  await submit();
  await ready("#race-input-alert .bad");
  await form("f1","","0.001, 0.05, 0.1");
  await field("seeds").fill("0,1,2,3,4,5");
  await submit();
  await ready("#race-input-alert .bad");
  assert.equal(requests("race-preview").length,0);
  await form("uar","0.812");
  await stalePreview();
  await stalePreview(second);
  assert.equal(await field("target").inputValue(),"");
  await delayedProject(primary);
  await form("val_loss","1000","0.025，0.1，0.5","2,5,8");
  await review();
  assert.deepEqual(requests("race-preview").at(-1),{
    project:primary,seeds:[7,11],rates:[25,100,500],epochs:[2,5,8],metric:"val_loss",target:1000000
  });
  assert.match(await find("#race-review .race-total").innerText(),/12 项任务 · 48 个/);
  assert.equal(await find("#race-review li").count(),3);
  await field("target").fill("");
  assert.equal(await find("#race-review").count(),0);
  await review();
  await capture("budget","#race-review");
  await consent("race-start");
  await capture("consent");
  await page.keyboard.press("Escape");
  await previewReady();
  assert.equal(cursor(),before);
  assert.equal(races(primary).length,0);
  assert.equal(cli("tasks").items.length,0);
  assert.equal(requests("race-start").length,0);
}

async function navigate(item) {
  step("exact plan and task links, focus retention, second project isolation");
  await capture("active");
  await page.setViewportSize(mobile);
  await capture("active-mobile");
  await find("#race-summary-1").press("Enter");
  await find("#race-original-title").press("Enter");
  await action("follow").click();
  await ready(".local-tracking");
  const count=requests("race").length;
  const deadline=Date.now()+15000;
  while (requests("race").length===count && Date.now()<deadline) await pause(100);
  assert(requests("race").length>count);
  await detailReady(item.id);
  assert.equal(await find("#race-trials-1[open],#race-original[open]").count(),2);
  await action("follow").click();
  await detailReady(item.id);
  assert.equal(await find(".local-tracking").count(),0);
  await capture("tasks-mobile","#race-trials-1");
  const task=item.rounds[0].trials[0].id;
  await find("#race-task-"+task).press("Enter");
  await ready('h1:text-is("任务详情")');
  assert.equal(context(),"#task/"+task);
  assert.equal(requests("task").at(-1).task,task);
  await page.goBack();
  await detailReady(item.id);
  await action("race-plan").click();
  await ready('[data-plan="'+item.plans[0]+'"]');
  assert.equal(await find(".local-plans [data-plan]").count(),1);
  assert.equal(requests("plans").at(-1).plan,item.plans[0]);
  await page.goBack();
  await detailReady(item.id);
  await list(item.project);
  assert.equal(await find(".race-history li").count(),1);
  await action("race-history").press("Enter");
  assert.equal(await page.evaluate(()=>document.activeElement.id),"race-list");
  await capture("history-mobile","#race-list");
}

async function closeRace(project) {
  step("manual close preserves every queued task and checks the original revision");
  await form("f1","0.845");
  await review();
  await capture("preview-mobile","#race-review");
  const item=await startRace(project);
  await consent("race-close");
  await capture("close-mobile");
  assert.match(await find("#dialog").innerText(),/不会取消已入队/);
  await find("#dialog-close").click();
  await detailReady(item.id);
  assert.equal(requests("race-close").length,0);
  await consent("race-close");
  await approve();
  await detailReady(item.id,"CLOSED");
  assert.equal(await action("race-close").count(),0);
  const sent=requests("race-close").at(-1);
  assert.deepEqual(sent,{race:item.id,revision:item.revision,request:sent.request});
  const closed=race(item.id);
  assert.deepEqual(closed.rounds,item.rounds);
  assert.equal(closed.remaining_trials,2);
  assert.equal(requests("cancel").length,0);
  await list(project);
  await page.setViewportSize(desktop);
  return item;
}

async function reconcile(actionName) {
  await find("#shell:not([aria-busy]) #local-warning .bad").waitFor();
  assert.match(await find("#local-warning").innerText(),/待核对/);
  const count=requests(actionName).length;
  await find('#local-warning [data-action="reload"]').click();
  await ready(".race-uncertain");
  const requestId=requests(actionName).at(-1).request;
  assert((await find(".race-uncertain").innerText()).includes(requestId));
  assert.equal(requests(actionName).length,count);
  assert.equal(intercept,null);
  assert.equal(await find('#race-form [type="submit"]:enabled,[data-action="race-close"]:enabled').count(),0);
}

async function checked() {
  await consent("race-checked");
  await approve();
  await ready();
  assert.equal(await find(".race-uncertain").count(),0);
}

async function lost(project) {
  step("drop real start and close responses after commit, require reconciliation, no retry");
  const drop=action=>{
    intercept={action,send:async route=>{
      const response=await route.fetch({maxRedirects:0});
      assert(response.ok());
      await response.dispose();
      return route.abort();
    }};
  };
  await form("accuracy","0.5");
  await review();
  await consent("race-start");
  const before=races(project).length;
  drop("race-start");
  await approve();
  await reconcile("race-start");
  const history=races(project);
  assert.equal(history.length,before+1);
  const item=history[0];
  await find('.race-history li[data-race="'+item.id+'"] a.btn').click();
  await detailReady(item.id);
  assert(await action("race-close").isDisabled());
  await checked();
  await consent("race-close");
  drop("race-close");
  await approve();
  await reconcile("race-close");
  assert.equal(race(item.id).state,"CLOSED");
  await checked();
  await list(project);
}

async function staleClose(project) {
  step("another operator closes while the confirmation is open");
  await form("val_loss");
  await review();
  const item=await startRace(project);
  await consent("race-close");
  const closed=cli("race-close","--race",item.id,"--revision",String(item.revision),"--request",request()).race;
  assert.equal(closed.state,"CLOSED");
  await approve();
  await find("#shell:not([aria-busy]) #local-warning .bad").waitFor();
  assert.match(await find("#local-warning").innerText(),/RACE_CLOSED/);
  assert(await action("race-close").isDisabled());
  await find('#local-warning [data-action="reload"]').click();
  await detailReady(item.id,"CLOSED");
  assert.equal(await find(".race-uncertain").count(),0);
  await list(project);
}

async function goalAndIncomplete(project) {
  step("zero is a real target, cancelled trial suppresses ranks");
  await form("accuracy","0");
  await review();
  assert.match(await find("#race-review").innerText(),/准确率 ≥ 0/);
  const target=await startRace(project);
  assert.equal(target.target,0);
  await list(project);
  await form("uar");
  await review();
  const broken=await startRace(project);
  cli("cancel","--task",broken.rounds[0].trials[0].id);
  await action("reload").click();
  await ready('[data-decision="INCOMPLETE"]');
  const cancelled=race(broken.id);
  assert.equal(cancelled.rounds[0].decision.outcome,"INCOMPLETE");
  assert(cancelled.rounds[0].decision.groups.every(g=>g.rank===null));
  assert.equal(await find(".race-table tbody tr").first().getByText("—",{exact:true}).count(),3);
  await list(project);
  // The fixed classifier and split predict identical class counts at these two rates.
  await form("accuracy","","0.017,0.018","1,2");
  await review();
  const tied=await startRace(project);
  await list(project);
  return {target,broken,tied};
}

async function view(id) {
  await find('.race-history li[data-race="'+id+'"] a.btn').click();
  await detailReady(id);
}

async function decisions(full,closed,{target,broken,tied}) {
  step("resume the real worker, verify conditional promotion and terminal readback");
  await view(full.id);
  const starts=requests("race-start").length,closes=requests("race-close").length;
  assert.equal(cli("resume").mode,"RUNNING");
  await page.reload();
  await detailReady(full.id);
  const deadline=Date.now()+120000;
  let history;
  do {
    history=races(full.project);
    if (history.every(r=>r.state!=="ACTIVE")) break;
    assert(Date.now()<deadline);
    await pause(350);
  } while (true);
  const result=race(full.id);
  assert.equal(result.state,"COMPLETE");
  assert.deepEqual(result.rounds.map(r=>r.decision.outcome),["PROMOTE","PROMOTE","COMPLETE"]);
  assert.equal(result.used_trials,12);
  assert.equal(result.used_work,48);
  assert.equal(result.remaining_work,0);
  assert.equal(race(target.id).state,"TARGET_MET");
  assert.equal(race(target.id).plans.length,1);
  assert.equal(race(broken.id).state,"INCOMPLETE");
  const tie=race(tied.id);
  assert.equal(tie.state,"TIED");
  assert.equal(tie.plans.length,1);
  assert.deepEqual(tie.rounds[0].decision.groups.map(g=>g.rank),[1,1]);
  assert.equal(tie.rounds[0].decision.selected.length,0);
  const ended=race(closed.id);
  assert.equal(ended.state,"CLOSED");
  assert.equal(ended.rounds.length,1);
  assert(ended.rounds[0].trials.every(t=>t.state==="SUCCEEDED"));
  await action("reload").click();
  await detailReady(full.id,"COMPLETE");
  assert.equal(await action("race-close").count(),0);
  assert.equal(await find(".race-round").count(),3);
  for (const round of result.rounds) {
    const section=find('[data-round="'+round.index+'"]');
    assert.equal(await section.getAttribute("data-decision"),round.decision.outcome);
    const rows=section.locator(":scope > table tbody tr");
    assert.equal(await rows.count(),round.decision.groups.length);
    for (const [i,g] of round.decision.groups.entries()) {
      const cells=rows.nth(i).locator("td");
      assert.deepEqual(await cells.allTextContents(),["2 / 2",String(g.mean),String(g.stdev),String(g.rank)]);
    }
  }
  await capture("result");
  await action("theme").click();
  await page.setViewportSize(mobile);
  await capture("result-mobile-dark",".race-round");
  await list(full.project);
  await view(target.id);
  await detailReady(target.id,"TARGET_MET");
  await list(full.project);
  await view(broken.id);
  await detailReady(broken.id,"INCOMPLETE");
  await list(full.project);
  await view(tied.id);
  await detailReady(tied.id,"TIED");
  assert.match(await find(".race-round").innerText(),/晋级线并列/);
  assert.equal(requests("race-start").length,starts);
  assert.equal(requests("race-close").length,closes);
  await page.setViewportSize(desktop);
  await action("theme").click();
  await list(full.project);
}

async function pagination(full) {
  step("two genuine history pages, older search recovery and read failure");
  const project=full.project;
  assert.equal(cli("pause").mode,"PAUSED");
  const input=["--project",project,"--seeds","7","11","--rates","25","100",
    "--epochs","2","5","--metric","val_loss"];
  const approved=cli("race-preview",...input).preview.digest;
  for (let i=0;i<4;i++) {
    const item=cli("race-start",...input,"--reviewed",approved,"--request",request()).race;
    cli("race-close","--race",item.id,"--revision",String(item.revision),"--request",request());
  }
  const history=races(project).map(r=>r.id);
  assert.equal(history.length,11);
  const shown=()=>find(".race-history li").evaluateAll(nodes=>nodes.map(n=>n.dataset.race));
  await action("reload").click();
  await listReady();
  assert.deepEqual(await shown(),history.slice(0,10));
  await action("next").press("Enter");
  await listReady();
  assert.deepEqual(await shown(),[full.id]);
  assert.equal(await page.evaluate(()=>document.activeElement.id),"race-list");
  assert.equal(await action("next").isDisabled(),true);
  await action("previous").click();
  await listReady();
  assert.deepEqual(await shown(),history.slice(0,10));
  await action("next").click();
  await listReady();
  await view(full.id);
  await page.reload();
  await detailReady(full.id,"COMPLETE");
  await list(project);
  await form();
  await review();
  intercept={action:"race-preview",send:route=>route.abort()};
  await submit();
  await find("#shell:not([aria-busy]) #local-warning .bad").waitFor();
  assert.equal(await find("#race-review").count(),0);
  assert.match(await find("#local-warning").innerText(),/CONNECTION_LOST/);
  assert(await field("rates").isDisabled());
  await find('#local-warning [data-action="reload"]').click();
  await listReady();
  assert.equal(intercept,null);
  assert.equal(await find(".race-uncertain").count(),0);
  assert.deepEqual(races(project).map(r=>r.id),history);
}

async function exercise(projects) {
  await previews(projects);
  step("approve the reviewed learning-rate search");
  const full=await startRace(projects.primary);
  await navigate(full);
  await select(projects.second);
  assert.equal(await find(".race-history li").count(),0);
  await select(projects.primary);
  const closed=await closeRace(projects.primary);
  await lost(projects.primary);
  await staleClose(projects.primary);
  const goals=await goalAndIncomplete(projects.primary);
  await decisions(full,closed,goals);
  await pagination(full);
  assert.equal(races(projects.second).length,0);
  assert.deepEqual(issues,[]);
}

try {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  const projects=prepare();
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  await pair();
  await exercise(projects);
  await page.close();
  stop();
  console.log("Racing passed · preview, conditional start, independent closure, lost responses, real decisions, desktop and 390px.");
} catch (error) {
  console.error("Racing failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-racing\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try { stop(); } catch { console.error("Stop not verified");process.exitCode=1; }
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-racing-")) {
    rmSync(base,{recursive:true});
  }
}
