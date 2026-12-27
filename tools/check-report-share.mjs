/** Review and revoke one-report grants against a disposable controller and real Chromium.
 * node tools/check-report-share.mjs --source
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-report-share.mjs --require-wheel
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {existsSync,mkdtempSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

const source=process.argv[2]==="--source";
const older=["--dev13","--dev14","--dev15"].includes(process.argv[3]);
assert(process.argv.length===(older?4:3) && (source || process.argv[2]==="--require-wheel"));
const schema=process.argv[3]==="--dev15"?8007:older?8006:8008;
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
const base=mkdtempSync(join(tmpdir(),"lm-report-share-"));
const home=join(base,"封存 & 授权");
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
  console.log("Report sharing · %s at %d ms",stage,Date.now()-since);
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
  await page.screenshot({path:join(shots,"local-share-"+name+".png"),animations:"disabled",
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
const row=id=>find('li[data-grant="'+id+'"]');
const records=()=>cli("grants","--limit","50").grants;
const cursor=()=>cli("events","--latest").next;
async function nav(key,title) {
  if (await find("#menu-open").isVisible()) await action("menu");
  await find('nav a[href="#'+key+'"]').click();
  await page.getByRole("heading",{level:1,name:title,exact:true}).waitFor();
  await ready();
  await width();
}
async function openReport(report) {
  await nav("reports","历史报告");
  await find('a[href="#report/'+report.id+'"]').click();
  await find("#share-report").waitFor();
  await ready();
  assert.equal(await find("#local-paired").count(),1);
  assert.equal(await find("#share-report [name=minutes]").inputValue(),"15");
  assert.equal(await find("#share-report select").count(),0);
  await width();
}
async function validateRoles() {
  const roles=await find("#delegate select[name=role] option").evaluateAll(items=>items.map(i=>i.value));
  assert.deepEqual(roles,["read","prepare","execute"]);
  assert.equal(await find('#delegate a[href="#reports"]').count(),1);
  assert(requests("grants").every(r=>r.limit===20 && (!r.before || Number.isInteger(r.before))));
}
async function review(report,minutes) {
  const input=find("#share-report [name=minutes]");
  await input.fill(String(minutes));
  await input.press("Enter");
  await find("dialog[open] .confirm-digest").waitFor();
  assert(await find("#dialog-approve").isDisabled());
  assert.equal(await find("#dialog .confirm-digest").textContent(),report.sha256);
  const words=await find("#dialog").textContent();
  for (const expected of [report.id,minutes+" 分钟",report.rows+" 条逐轮记录","不能操作训练任务",
    "不会取得项目名称","不逐次记录读取"]) assert(words.includes(expected));
  await width();
}
async function cancel() {
  await find("#dialog-close").click();
  await ready();
}
async function issue(report,minutes,shot) {
  const before=Date.now(),count=requests("grant").length;
  await review(report,minutes);
  await find("#acknowledge").check();
  await capture(shot);
  await find("#dialog-approve").click();
  await find("#grant-list").waitFor();
  await ready();
  assert.equal(requests("grant").length,count+1);
  const {request,...args}=requests("grant").at(-1);
  assert.match(request,/^[a-f0-9]{32}$/);
  assert.deepEqual(args,{project:report.project,role:"report",report:report.id,digest:report.sha256,
    seconds:minutes*60});
  const item=records()[0];
  assert.deepEqual(item.snapshot,{report:report.id,sha256:report.sha256});
  assert.equal(item.role,"report");
  assert.equal(item.revoked,null);
  assert.equal(item.project,report.project);
  assert(!("permit" in item));
  const issued=Date.parse(item.expires)-minutes*60000;
  assert(issued>=before-2000 && issued<=Date.now());
  assert.equal(await row(item.id).getAttribute("data-role"),"report");
  assert.equal(await row(item.id).locator('a[href="#report/'+report.id+'"]').count(),1);
  assert.equal(await row(item.id).locator('[data-value="'+report.sha256+'"]').count(),1);
  assert.equal(await find("li[data-grant]:focus").getAttribute("data-grant"),item.id);
  await validateRoles();
  await width();
  return item;
}
async function checkPage(index,group,more) {
  await ready();
  assert.deepEqual(await find("li[data-grant]").evaluateAll(items=>items.map(i=>i.dataset.grant)),
    group.map(g=>g.id));
  const pager=find(".local-grant-pages");
  assert((await pager.textContent()).includes("第 "+index+" 页"));
  assert.equal(await pager.locator('[data-action="previous"]').isDisabled(),index===1);
  assert.equal(await pager.locator('[data-action="next"]').isDisabled(),!more);
  await width();
}
async function beginRevoke(grant) {
  await row(grant.id).locator('[data-action="revoke"]').click();
  await find("dialog[open] .confirm-digest").waitFor();
  assert.equal(await find("#dialog .confirm-digest").textContent(),grant.snapshot.sha256);
  const words=await find("#dialog").textContent();
  assert(words.includes(grant.id) && words.includes(grant.snapshot.report));
  await width();
}
async function prepare() {
  const project=cli("register","--name","参数与种子复核").project.id;
  const grid=cli("draft","--project",project,"--seeds","11","13","--rates","25","75","--epochs","12").plan;
  const approved=["--plan",grid.id,"--digest",grid.digest];
  cli("approve",...approved);
  const tasks=cli("enqueue",...approved).tasks;
  assert.equal(tasks.length,4);
  const deadline=Date.now()+80000;
  for (;;) {
    const items=cli("tasks","--project",project).items;
    assert.equal(items.length,4);
    if (items.every(t=>t.state==="SUCCEEDED")) break;
    assert(Date.now()<deadline && items.every(t=>["SUCCEEDED","QUEUED","RUNNING"].includes(t.state)));
    await new Promise(resolve=>setTimeout(resolve,160));
  }
  const ids=tasks.map(t=>t.id);
  const a=cli("report-save","--tasks",...ids).report;
  const b=cli("report-save","--tasks",...ids.slice(0,2)).report;
  assert.equal(a.rows,48);
  assert.equal(b.rows,24);
  assert.notEqual(a.sha256,b.sha256);
  const archive=cli("report","--report",a.id);
  return {a,b,archive};
}
async function checkSharing() {
  step("four real trials, two distinct archived reports in one project");
  const {a,b,archive}=await prepare();
  await pair();
  await nav("agents","Agent 授权");
  await validateRoles();
  await checkPage(1,[],false);
  step("role selection, invalid durations, review only, cancellation");
  await openReport(a);
  await capture("report");
  await find("#share-report [name=minutes]").fill("31");
  await action("zone");
  assert.equal(await find("#share-report [name=minutes]").inputValue(),"31");
  await action("zone");
  const original=cursor();
  for (const bad of ["0","1441","1.5"]) {
    const minutes=find("#share-report [name=minutes]");
    await minutes.fill(bad);
    assert(!await minutes.evaluate(e=>e.checkValidity()));
    await find("#share-report [type=submit]").click();
    assert.equal(await find("dialog[open]").count(),0);
  }
  await review(a,1);
  await cancel();
  assert.deepEqual(records(),[]);
  assert.equal(cursor(),original);
  assert.equal(requests("grant").length,0);
  step("first reviewed report grant, then twenty project grants");
  const first=await issue(a,15,"review");
  assert.equal(cli("diagnostics").diagnostics.active_grants.report,1);
  await capture("issued");
  for (let i=0;i<20;i++) {
    const grant=cli("grant","--project",a.project,"--role","read","--seconds","600").grant;
    assert.equal(grant.role,"read");
    assert(!grant.snapshot);
  }
  await action("theme");
  await page.setViewportSize(mobile);
  step("390px request and agent list, snapshots preserved across pages");
  await openReport(b);
  await capture("report-mobile");
  const second=await issue(b,1440,"review-mobile");
  const front=cli("grants","--limit","20");
  const tail=cli("grants","--limit","20","--before",String(front.next));
  assert.equal(front.grants.length,20);
  assert.equal(tail.grants.length,2);
  assert.equal(tail.grants[1].id,first.id);
  assert.equal(front.grants[0].id,second.id);
  assert.equal(tail.next,null);
  await checkPage(1,front.grants,true);
  await capture("first-page-mobile","#grant-list");
  await action("next");
  await checkPage(2,tail.grants,false);
  assert.deepEqual(requests("grants").at(-1),{before:front.next,limit:20});
  await capture("second-page-mobile","#grant-list");
  await action("previous");
  await checkPage(1,front.grants,true);
  assert.deepEqual(requests("grants").at(-1),{limit:20});
  await action("next");
  await checkPage(2,tail.grants,false);
  step("independent revocation, cancellation and diagnostics count");
  const before=cursor();
  await beginRevoke(first);
  await cancel();
  assert.equal(requests("revoke").length,0);
  assert.equal(cursor(),before);
  assert.equal(cli("diagnostics").diagnostics.active_grants.report,2);
  await beginRevoke(first);
  await capture("revoke-mobile");
  await find("#dialog-approve").click();
  await checkPage(2,tail.grants,false);
  assert.equal(requests("revoke").length,1);
  assert.equal(requests("revoke")[0].grant,first.id);
  assert.equal(await row(first.id).locator('[data-action="revoke"]').count(),0);
  assert((await row(first.id).textContent()).includes("已撤销"));
  const all=records();
  assert.equal(all.length,22);
  assert.deepEqual(all[0],second);
  assert.deepEqual(all.at(-1).snapshot,first.snapshot);
  assert(all.at(-1).revoked);
  const active=cli("diagnostics").diagnostics.active_grants;
  assert.equal(active.report,1);
  assert.equal(active.read,20);
  await row(first.id).locator("a").click();
  await find("#share-report").waitFor();
  await ready();
  assert.equal(new URL(page.url()).hash,"#report/"+a.id);
  await nav("settings","服务与诊断");
  await action("diagnostics");
  await find("dialog[open] #diagnostic-data").waitFor({state:"attached"});
  const diagnostics=JSON.parse(await find("#diagnostic-data").textContent());
  assert.equal(diagnostics.diagnostics.active_grants.report,1);
  assert(!JSON.stringify(diagnostics).includes(first.id));
  await cancel();
  step("concurrent CLI revocation and explicit refresh without a retry");
  await nav("agents","Agent 授权");
  await beginRevoke(second);
  cli("revoke","--grant",second.id);
  await find("#dialog-approve").click();
  await find("#local-warning").filter({hasText:"GRANT_DENIED"}).waitFor();
  assert(await row(second.id).locator('[data-action="revoke"]').isDisabled());
  await find('#local-warning [data-action="reload"]').click();
  await ready();
  assert.equal(requests("revoke").length,2);
  assert.equal(await row(second.id).locator('[data-action="revoke"]').count(),0);
  assert.equal(cli("diagnostics").diagnostics.active_grants.report,0);
  assert.deepEqual(cli("report","--report",a.id),archive);
  assert.equal(cli("report","--report",b.id).report.sha256,b.sha256);
  assert.deepEqual(issues,[]);
}
async function main() {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  await checkSharing();
  await page.close();
  stop();
  console.log("Verified 22 grants on 2 pages, 2 archived reports, independent revocation and 390px + desktop.");
}
try {
  await main();
} catch (error) {
  console.error("Report sharing failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-report-share\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-report-share-")) {
    rmSync(base,{recursive:true});
  }
}
