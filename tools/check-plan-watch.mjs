/** Exercise single-plan observations and their dedicated read-only grants against a disposable controller and real Chromium.
 * node tools/check-plan-watch.mjs --source
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-plan-watch.mjs --require-wheel
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {existsSync,mkdtempSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

const source=process.argv[2]==="--source";
assert(process.argv.length===3 && (source || process.argv[2]==="--require-wheel"));
const schema=8010;
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
assert(!shots || (isAbsolute(shots) && existsSync(shots)));
const base=mkdtempSync(join(tmpdir(),"lm-watch-"));
const home=join(base,"进度 & 目标");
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
  console.log("Plan watch · %s at %d ms",stage,Date.now()-since);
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
    [...document.querySelectorAll("dialog[open] .dialog-body, #watch-target, #watch-share, #watch-output .panel")]
      .every(e=>e.scrollWidth<=e.clientWidth+1)));
}
async function capture(name,focus) {
  await width();
  if (!shots) return;
  await page.waitForFunction(()=>getComputedStyle(document.getElementById("notice")).opacity==="0");
  if (focus) await find(focus).evaluate(element=>element.scrollIntoView({block:"start"}));
  else await page.evaluate(()=>window.scrollTo(0,0));
  await page.screenshot({path:join(shots,"watch-"+name+".png"),animations:"disabled",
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
      if (name==="plan-watch" && hold) {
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
const grants=()=>cli("grants").grants;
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


const row=p=>find('li[data-plan="'+p.id+'"]');
const grantRow=g=>find('li[data-grant="'+g.id+'"]');
const button=(name,scope=page)=>scope.locator('[data-action="'+name+'"]:visible').first();
const goal=(p,metric,threshold)=>({plan:p.id,digest:p.digest,metric,threshold});
const read=(p,metric,threshold)=>cli("plan-watch","--plan",p.id,"--digest",p.digest,
  "--metric",metric,"--threshold",String(threshold)).watch;
async function nav(key,title) {
  if (await find("#menu-open").isVisible()) await find("#menu-open").click();
  await find('nav a[href="#'+key+'"]').click();
  await page.getByRole("heading",{level:1,name:title,exact:true}).waitFor();
  await ready();
  await width();
}
async function openPlan(p) {
  await button("watch-plan",row(p)).press("Enter");
  await find("#watch-result").waitFor();
  await ready();
  assert.equal(new URL(page.url()).hash,"#watch/"+p.id);
  assert.deepEqual(requests("plans").at(-1),{plan:p.id,limit:1});
  assert.deepEqual(requests("tasks").at(-1),{project:p.project,plan:p.id,limit:20});
  await width();
}
async function verify(p,metric,threshold,verdict,next) {
  const expected=read(p,metric,threshold);
  assert.equal(expected.verdict,verdict);
  assert.equal(expected.next_step,next);
  assert.deepEqual(requests("plan-watch").at(-1),goal(p,metric,threshold));
  assert.equal(await find("[data-verdict]").getAttribute("data-verdict"),expected.verdict);
  assert.equal(await find("[data-advice]").getAttribute("data-advice"),expected.next_step);
  assert.equal(await find(".watch-summary .hash").getAttribute("data-value"),expected.evidence);
  const progress=find(".watch-progress progress");
  assert.equal(await progress.getAttribute("value"),String(expected.completed_epochs));
  assert.equal(await progress.getAttribute("max"),String(expected.total_epochs));
  assert.deepEqual(await find(".watch-progress dd").allTextContents(),
    [expected.finished+" / "+expected.total,String(expected.succeeded),String(expected.held)]);
  const groups=await find(".watch-groups li").evaluateAll(rows=>rows.map(r=>[r.dataset.rate,r.dataset.reached]));
  assert.deepEqual(groups,expected.groups.map(g=>[String(g.rate),String(g.reached)]));
  const jobs=cli("tasks","--plan",p.id,"--project",p.project).items;
  assert.equal(jobs.length,expected.total);
  const actual=await find("[data-watch-task]").evaluateAll(rows=>rows.map(r=>({
    id:r.dataset.watchTask,target:r.querySelector("a").getAttribute("href"),
    value:r.querySelector(".watch-value").title,epoch:r.querySelector("progress").value
  })));
  assert.deepEqual(actual,expected.trials.map(t=>{
    const item=jobs.find(job=>job.seed===t.seed && job.rate===t.rate);
    return {id:item.id,target:"#task/"+item.id,value:String(t.value ?? ""),epoch:t.epoch};
  }));
  await width();
}
async function target(metric,value) {
  await find("#watch-metric").selectOption(metric);
  await find("#watch-threshold").fill(value);
  assert.equal(await find("#watch-result,#watch-share").count(),0);
  await find("#watch-threshold").press("Enter");
  await ready();
  assert.equal(await page.evaluate(()=>document.activeElement.id),"watch-result");
}
function setup() {
  step("pause a disposable CPU queue and prepare three independent grids");
  cli("pause");
  const project=cli("register","--name","主实验 观察").project;
  const draft=(seeds,rates)=>cli("draft","--project",project.id,
    "--seeds",...seeds.map(String),"--rates",...rates.map(String),"--epochs","3").plan;
  const p=draft([31,0,7],[201,50]);
  const jobs=enqueue(p);
  const small=draft([11],[203]);
  const [parent]=enqueue(small);
  const partial=draft([23,17],[75]);
  const [cancelled,other]=enqueue(partial);
  cli("cancel","--task",cancelled.id);
  const draftOnly=draft([18],[50]);
  return {project,p,jobs,small,parent,partial,other,draftOnly};
}

async function pending({p,jobs,draftOnly}) {
  step("paused grid, released and held jobs, exact operator links, no write on preview");
  await pair();
  const before=cursor();
  await nav("plans","草稿与审批");
  assert.equal(await button("watch-plan",row(draftOnly)).count(),0);
  await openPlan(p);
  await verify(p,"accuracy",825,"IN_PROGRESS","WAIT");
  await target("f1",".625");
  await verify(p,"f1",625,"IN_PROGRESS","WAIT");
  await capture("paused");
  assert.equal(cursor(),before);
  const held=jobs[0];
  cli("schedule","--task",held.id,"--priority","5","--revision","0","--hold");
  await button("reload").click();
  await ready();
  await verify(p,"f1",625,"IN_PROGRESS","REVIEW_HOLDS");
  const item=find('[data-watch-task="'+held.id+'"]');
  assert((await item.innerText()).includes("单项暂缓"));
  await item.locator("a").click();
  await page.getByRole("heading",{level:1,name:"任务详情"}).waitFor();
  await ready();
  assert.equal(requests("task").at(-1).task,held.id);
  await page.goBack();
  await find("#watch-result").waitFor();
  await ready();
  await verify(p,"f1",625,"IN_PROGRESS","REVIEW_HOLDS");
  await find('.tools [data-action="theme"]').click();
  await page.setViewportSize(mobile);
  await capture("mobile");
  await capture("trials",".watch-trials");
  assert.equal(await page.locator("html").getAttribute("data-theme"),"dark");
}

async function dismiss() {
  await find("#dialog-close").click();
  await ready();
}
async function invalidAndRacing({p}) {
  step("invalid thousandths and editing the target during a slow read");
  const before=requests("plan-watch").length;
  for (const value of ["1.001","0.1521","1e-1","-0.25"]) {
    await find("#watch-threshold").fill(value);
    await find("#watch-threshold").press("Enter");
    await find('dialog[open]').waitFor();
    assert((await find("#dialog").innerText()).includes("WATCH_THRESHOLD"));
    await dismiss();
    assert.equal(await find("#watch-share").count(),0);
  }
  assert.equal(requests("plan-watch").length,before);
  const waiting=new Promise(resolve=>{hold=resolve;});
  await find("#watch-threshold").fill("1");
  await find("#watch-submit").click();
  await Promise.race([waiting,delay(15000).then(()=>{throw Error("Missing progress request");})]);
  await find("#watch-threshold").fill("0.601");
  await find("#watch-submit").click();
  release();
  await ready();
  assert.equal(requests("plan-watch").length,before+1);
  assert.equal(await find("#watch-threshold").inputValue(),"0.601");
  assert.equal(await find("#watch-share,#watch-result").count(),0);
  await target("uar","0.601");
  await verify(p,"uar",601,"IN_PROGRESS","REVIEW_HOLDS");
}
async function grantPreview(p) {
  await find("#watch-minutes").fill("10");
  await find("#watch-minutes").press("Enter");
  await find("dialog[open] #acknowledge").waitFor();
  const content=await find("#dialog").innerText();
  for (const key of [p.id,p.project,p.digest,"10 分钟","UAR","0.601","逐轮值","暂缓状态","0.201","0.05"]) {
    assert(content.includes(key));
  }
  assert.equal(await find("dialog[open] .confirm-digest").innerText(),p.digest);
  assert(await find("#dialog-approve").isDisabled());
  await find("#acknowledge").check();
  assert(await find("#dialog-approve").isEnabled());
  await width();
}
async function issue({p}) {
  step("explicit scope and lifetime, dismiss, approve once, bind receipt to CLI");
  const before=cursor();
  for (const minutes of ["0","1441","1.2"]) {
    await find("#watch-minutes").fill(minutes);
    await find("#watch-minutes").press("Enter");
    assert.equal(await find("dialog[open]").count(),0);
  }
  await grantPreview(p);
  await capture("scope-mobile");
  await dismiss();
  assert.equal(grants().length,0);
  assert.equal(requests("grant").length,0);
  assert.equal(cursor(),before);
  await page.setViewportSize(desktop);
  await grantPreview(p);
  await capture("scope");
  await find("#dialog-approve").press("Enter");
  await find("#grant-list").waitFor();
  await ready();
  assert.equal(requests("grant").length,1);
  const {request,...args}=requests("grant")[0];
  assert.match(request,/^[a-f0-9]{32}$/);
  const expected=goal(p,"uar",601);
  assert.deepEqual(args,{...expected,project:p.project,role:"watch",seconds:600});
  const all=grants(),g=all[0];
  assert.equal(all.length,1);
  assert.equal(g.role,"watch");
  assert.equal(g.project,p.project);
  assert.equal(g.revoked,null);
  assert.deepEqual(g.watch,expected);
  assert.equal(g.permit,undefined);
  assert.equal(g.snapshot,undefined);
  assert.equal(await grantRow(g).getAttribute("data-role"),"watch");
  assert.equal(await find("#delegate option[value=watch]").count(),0);
  assert(await grantRow(g).evaluate(el=>el===document.activeElement));
  const line=await grantRow(g).innerText();
  assert(line.includes("UAR") && line.includes("0.601") && line.includes("可用"));
  await capture("granted");
  await button("watch-open",grantRow(g)).click();
  await find("#watch-result").waitFor();
  await ready();
  await verify(p,"uar",601,"IN_PROGRESS","REVIEW_HOLDS");
  assert.equal(new URL(page.url()).hash,"#watch/"+p.id);
  return g;
}

// This independent process uses the public grant reference, never returning its credential.
function peer(g,action="watch-status",params={}) {
  return run(["-c",`
import json,sys
from pathlib import Path
source,home,ref,action,query=sys.argv[1:]
if source: sys.path.insert(0,source)
from labmoor.controller import client
from labmoor.private import Problem
try:
    data=client.call(Path(home),action,json.loads(query),grant=ref)
except Problem as exc:
    data={"error":exc.code}
print(json.dumps(data))
`,source?root:"",home,g.id,action,JSON.stringify(params)]);
}
async function diagnostics(count) {
  await nav("settings","服务与诊断");
  await button("diagnostics").click();
  await find("#diagnostic-data").waitFor({state:"attached"});
  const content=await find("dialog[open]").innerText();
  for (const text of ["待审 / 批准过期","单份报告授权","单计划观察授权","参数模板","模板版本"]) {
    assert(content.includes(text));
  }
  const d=JSON.parse(await find("#diagnostic-data").textContent()).diagnostics;
  assert.equal(d.schema,schema);
  assert.equal(d.active_grants.watch,count);
  await dismiss();
}
async function restart({p},g) {
  step("disconnect, disable stale writes, restart the same root and pair afresh");
  const original=peer(g).watch;
  assert.deepEqual(original,read(p,"uar",601));
  assert.equal(peer(g,"tasks").error,"PERMISSION_DENIED");
  const before=cursor();
  stop();
  await button("reload").click();
  await find("#local-warning:not(:empty)").waitFor();
  assert((await find("#local-warning").innerText()).includes("CONNECTION_LOST"));
  assert(await find("#watch-share button").isDisabled());
  assert(await find("#watch-threshold").isDisabled());
  await capture("disconnected");
  await page.close();
  start();
  await pair();
  assert.equal(requests("grant").length,1);
  assert.equal(requests("revoke").length,0);
  assert(cursor()>=before);
  assert.deepEqual(grants(),[g]);
  assert.deepEqual(peer(g).watch,original);
  await diagnostics(1);
  await nav("grids","参数模板");
  await nav("measurements","指标文件");
  await nav("reports","历史报告");
  await nav("agents","Agent 授权");
  await button("watch-open",grantRow(g)).press("Enter");
  await find("#watch-result").waitFor();
  await ready();
  await verify(p,"uar",601,"IN_PROGRESS","REVIEW_HOLDS");
  assert.equal(await find("#watch-threshold").inputValue(),"0.601");
  assert.equal(await find("#watch-metric").inputValue(),"uar");
  assert.equal(await find("#watch-minutes").inputValue(),"15");
}
async function terminal({p,jobs,small,parent,partial,other},g) {
  step("finish independent runs, check curve pages, all-trials comparison and service verdicts");
  cli("schedule","--task",jobs[0].id,"--priority","5","--revision","1","--release");
  cli("resume");
  await complete([...jobs,parent,other]);
  await button("reload").click();
  await ready();
  const out=read(p,"uar",601);
  assert(["MET","MISSED"].includes(out.verdict));
  await verify(p,"uar",601,out.verdict,out.next_step);
  assert.deepEqual(peer(g).watch,out);
  const {rate,seed}=jobs[0];
  const first=peer(g,"watch-curve",{rate,seed,limit:2}).curve;
  assert.equal(first.next,2);
  const last=peer(g,"watch-curve",{rate,seed,after:first.next}).curve;
  assert.equal(last.next,null);
  assert.deepEqual([...first.points,...last.points],
    cli("task","--task",jobs[0].id).points.map(({epoch,uar})=>({epoch,value:uar})));
  for (const key of [p.id,p.project,g.id,...jobs.map(job=>job.id)]) {
    assert(!JSON.stringify([out,first,last]).includes(key));
  }
  await target("val_loss","0");
  await verify(p,"val_loss",0,"MISSED","REVISIT_GRID");
  await target("val_loss","1000");
  await verify(p,"val_loss",1000000,"MET","REVIEW_RESULTS");
  await target("accuracy","0");
  await verify(p,"accuracy",0,"MET","REVIEW_RESULTS");
  await capture("met");
  assert.deepEqual(peer(g).watch,out);
  await button("watch-compare").click();
  await page.getByRole("heading",{level:1,name:"结果对比"}).waitFor();
  await ready();
  assert.deepEqual(requests("compare").at(-1).tasks.sort(),jobs.map(job=>job.id).sort());
  await page.goBack();
  await find("#watch-result").waitFor();
  await ready();
  const job=find('[data-watch-task="'+jobs[0].id+'"]');
  await job.locator("a").click();
  await find(".sample-table").waitFor();
  await ready();
  assert.equal(await find(".sample-table tbody tr").count(),3);
  await button("watch-plan").click();
  await find("#watch-result").waitFor();
  await ready();
  await button("watch-source").click();
  await row(p).waitFor();
  await ready();
  assert.equal(await find("li[data-plan]").count(),1);
  assert(await row(p).evaluate(el=>el===document.activeElement));
  await button("review-clear").click();
  await row(partial).waitFor();
  await ready();
  await openPlan(partial);
  await verify(partial,"accuracy",825,"INCOMPLETE","CHECK_TRIALS");
  assert.equal(await find(".watch-progress progress").getAttribute("value"),"3");
  await capture("incomplete");
  await nav("plans","草稿与审批");
  await openPlan(small);
  await verify(small,"accuracy",825,"INSUFFICIENT_SEEDS","ADD_SEEDS");
  const continued=cli("continuation","--task",parent.id,"--epochs","4").plan;
  const child=enqueue(continued);
  await complete(child);
  await nav("plans","草稿与审批");
  assert.equal(await button("watch-plan",row(continued)).count(),0);
  const before=requests("plan-watch").length;
  await page.evaluate(id=>{location.hash="#watch/"+id;},continued.id);
  await find("main .note.warn").waitFor();
  await ready();
  assert.equal(await find("#watch-share,#watch-result").count(),0);
  assert.equal(requests("plan-watch").length,before);
}
async function revoke({p},g) {
  step("revoke precisely one authorization and reopen as operator without reissuing");
  const all=tasks();
  const independent=cli("grant","--role","read","--project",p.project,"--seconds","300").grant;
  assert.equal(peer(independent).error,"PERMISSION_DENIED");
  await page.setViewportSize(mobile);
  await nav("agents","Agent 授权");
  assert.equal(await button("watch-open",grantRow(independent)).count(),0);
  await button("revoke",grantRow(g)).click();
  await find("dialog[open] .confirm-digest").waitFor();
  const text=await find("dialog[open]").innerText();
  for (const key of [p.id,p.digest,g.id,"UAR","0.601","已披露"]) assert(text.includes(key));
  await capture("revoke-mobile");
  await dismiss();
  assert.equal(requests("revoke").length,0);
  await button("revoke",grantRow(g)).click();
  await find("#dialog-approve").press("Enter");
  await ready();
  const {request,...args}=requests("revoke")[0];
  assert.match(request,/^[0-9a-f]{32}$/);
  assert.deepEqual(args,{grant:g.id});
  assert.equal(requests("revoke").length,1);
  assert.equal(await button("revoke",grantRow(g)).count(),0);
  assert((await grantRow(g).innerText()).includes("已撤销"));
  assert(await grantRow(g).evaluate(el=>el===document.activeElement));
  const reread=grants();
  assert.deepEqual(reread.find(item=>item.id===independent.id),independent);
  assert(reread.find(item=>item.id===g.id).revoked);
  assert.equal(peer(g).error,"GRANT_REVOKED");
  assert.equal(peer(independent,"health").role,"read");
  assert.deepEqual(tasks(),all);
  await capture("revoked-mobile","[data-role=watch]");
  await button("watch-open",grantRow(g)).click();
  await find("#watch-result").waitFor();
  await ready();
  assert.deepEqual(requests("plan-watch").at(-1),g.watch);
  assert.equal(peer(g).error,"GRANT_REVOKED");
  assert.equal(requests("grant").length,1);
  await diagnostics(0);
  cli("revoke","--grant",independent.id);
}

async function main() {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  const files=setup();
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  await pending(files);
  await invalidAndRacing(files);
  const grant=await issue(files);
  await restart(files,grant);
  await terminal(files,grant);
  await revoke(files,grant);
  assert.deepEqual(issues,[]);
  assert.deepEqual(actions.filter(x=>x.args.request).map(x=>x.name),["grant","revoke"]);
  await page.close();
  stop();
  console.log("Verified operator controls, read-only observation, same-root recovery and revocation.");
}
try {
  await main();
} catch (error) {
  console.error("Plan watch failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-plan-watch\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  if (release) release();
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-watch-")) {
    rmSync(base,{recursive:true});
  }
}
