/** Test versioned templates and run a historical variant against a disposable controller and real Chromium.
 * node tools/check-grid-templates.mjs --source
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-grid-templates.mjs --require-wheel
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {existsSync,mkdtempSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

import {browserOptions} from "./controller-releases.mjs";
const {source,schema,older}=browserOptions(16);
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
const base=mkdtempSync(join(tmpdir(),"lm-grid-templates-"));
const home=join(base,"参数 & 模板");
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
  console.log("Grid templates · %s at %d ms",stage,Date.now()-since);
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
  await page.screenshot({path:join(shots,"local-grid-"+name+".png"),animations:"disabled",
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
  await ready();
  if (await find("#menu-open").isVisible()) {
    await action("menu");
    await find('#menu-open[aria-expanded="true"]').waitFor();
  }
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

const title="分类头基线";
const save="template-save",apply="template-apply";
const entries=(...args)=>cli("templates","--limit","50",...args).items;
const revisions=id=>entries("--template",id);
const grid=()=>find("#grid-template");
const library=()=>nav("grids","参数模板");
const gridField=key=>find('#local-grid [name="'+key+'"]');
const delay=ms=>new Promise(done=>setTimeout(done,ms));
const changed=selector=>find(selector+' [data-changed="true"]').evaluateAll(rows=>rows.map(row=>row.dataset.field));
const fromGrid=(p,head)=>cli(save,...target(p),"--template",head.id,"--head",head.digest).template;
async function assertDetail(template,version,head) {
  await find('#grid-template[data-template="'+template.id+'"][data-version="'+version+'"]').waitFor();
  await ready();
  assert.equal(await grid().getAttribute("data-template"),template.id);
  assert.equal(await grid().getAttribute("data-version"),String(version));
  assert.equal(await grid().getAttribute("data-head"),head.digest);
  assert.equal(await find("#grid-version").inputValue(),String(version));
  assert.equal(await find(".grid-history li").count(),head.version);
  assert.equal(await gridField("after").count(),0);
  assert.equal(await gridField("project").getAttribute("type"),"hidden");
  assert.equal(await gridField("project").inputValue(),template.project);
  assert.equal((await find("nav [aria-current=page]").textContent()).trim(),"参数模板");
  await width();
}
async function checkedDialog() {
  await find("dialog[open]").waitFor();
  await width();
  assert(await find("#dialog-approve").isDisabled());
}
async function accept() {
  await checkedDialog();
  await find("#acknowledge").check();
  await find("#dialog-approve").click();
}
async function cancel() {
  await find("#dialog-close").click();
  await ready();
}
async function done(id) {
  const until=Date.now()+90000;
  while (true) {
    const current=cli("task","--task",id);
    if (current.task.state==="SUCCEEDED") return current;
    assert(["QUEUED","RUNNING"].includes(current.task.state));
    assert(Date.now()<until,"Timed out waiting for real CPU task");
    await delay(250);
  }
}
async function setup() {
  step("two projects, completed parent, dependent plan, continuation and closed draft");
  const a=cli("register","--name","语音分类").project,b=cli("register","--name","对照项目").project;
  const draft=(project,seeds,rate,epochs,priority,after="")=>cli("draft","--project",project.id,
    "--seeds",...seeds.map(String),"--rates",String(rate),"--epochs",String(epochs),"--priority",String(priority),
    ...(after?["--after",after]:[])).plan;
  const parent=draft(a,[31],40,2,5);
  cli("approve",...target(latest(parent.id)));
  const task=cli("enqueue",...target(latest(parent.id))).tasks[0];
  await done(task.id);
  const follow=cli("continuation","--task",task.id,"--epochs","4").plan;
  const one=draft(a,[7,19],50,4,8,task.id);
  const two=draft(a,[19,7],50,5,8);
  const three=draft(a,[7],55,6,0);
  const four=draft(a,[7],60,7,9);
  const peer=draft(b,[1],80,6,1);
  const foreign=cli(save,...target(latest(peer.id)),"--name",title).template;
  cli("review-close",...target(latest(two.id)),"--decision","DECLINE","--reason","PARAMETERS");
  return {a,b,follow,foreign,parent,one:latest(one.id),two:latest(two.id),
    three:latest(three.id),four:latest(four.id)};
}
async function saveDialog(p) {
  await button(p.id,"grid-save").click();
  await checkedDialog();
  assert.equal(await find("#dialog .confirm-digest").innerText(),p.digest);
  assert((await find("dialog").innerText()).includes("#"+p.review.revision));
  assert.equal(await find("#grid-destination").inputValue(),"");
}
async function selectAppend(t) {
  await find("#grid-destination").selectOption(t.id);
  assert.equal(await find("#grid-head").innerText(),t.head);
  assert(await find("#grid-name").isDisabled());
}
async function first({a,follow,one,foreign,parent}) {
  step("no continuation export, no private cross-project selection, exact name, cancellation");
  await pair();
  await allPlans();
  assert.equal(await button(follow.id,"grid-save").count(),0);
  assert((await row(follow.id).innerText()).includes("先复制为普通草稿"));
  assert.equal(await state(parent.id),"CONSUMED");
  assert.equal(await button(parent.id,"grid-save").count(),1);
  await select("local-project",a.id);
  const before=cursor();
  await saveDialog(one);
  assert.equal(await find('#grid-destination option[value="'+foreign.id+'"]').count(),0);
  assert((await find("#dialog").innerText()).includes(one.after));
  await find("#grid-name").fill(title);
  await capture("save");
  await cancel();
  assert.equal(cursor(),before);
  assert.equal(requests(save).length,0);
  await saveDialog(one);
  await find("#grid-name").fill(title);
  await accept();
  await grid().waitFor();
  await ready();
  const t=entries("--project",a.id)[0];
  verifyRequest(save,one,{name:title});
  assert.equal(t.project,a.id);
  assert.equal(t.version,1);
  assert.notEqual(t.id,foreign.id);
  assert.equal(t.plan,one.id);
  assert.equal(t.revision,one.review.revision);
  assert.equal(t.previous,null);
  assert.equal(t.name,title);
  assert.deepEqual(t.seeds,[7,19]);
  await assertDetail(t,1,t);
  assert((await find("#local-grid").innerText()).includes("无前置任务"));
  await find(".grid-title summary").press("Enter");
  await find(".grid-title [data-action=grid-plan]").press("Enter");
  await ready();
  assert.deepEqual(await current(),[one.id]);
  await saveDialog(one);
  await find("#grid-name").fill(title);
  await find("#acknowledge").check();
  assert(await find("#dialog-approve").isDisabled());
  assert((await find("#grid-save-warning").innerText()).includes("已有这个模板名"));
  await selectAppend(t);
  await find("#acknowledge").check();
  assert(await find("#dialog-approve").isDisabled());
  assert((await find("#grid-save-warning").innerText()).includes("参数都与最新版相同"));
  await cancel();
  assert.equal(requests(save).length,1);
  return t;
}
async function second({two},v1) {
  step("append parameters of a declined plan with ordered seed changes");
  await action("review-clear");
  await ready();
  assert.equal(await state(two.id),"DECLINED");
  await saveDialog(two);
  await selectAppend(v1);
  assert.deepEqual(await changed("#grid-save-preview"),["seeds","epochs"]);
  await capture("append");
  await accept();
  await grid().waitFor();
  await ready();
  const [v2,old]=revisions(v1.id);
  assert.equal(old.digest,v1.digest);
  assert.equal(old.head,v2.digest);
  assert.equal(v2.plan,two.id);
  assert.equal(v2.previous,v1.digest);
  assert.deepEqual(v2.seeds,[19,7]);
  verifyRequest(save,two,{template:v1.id,head:v1.digest});
  await assertDetail(v2,2,v2);
  await find('.grid-history li[data-version="2"] summary').click();
  assert.deepEqual(await changed(".grid-history"),["seeds","epochs"]);
  await capture("history",".grid-history");
  return v2;
}
async function variantDialog(v1,v2) {
  await find("#local-grid [type=submit]").click();
  await checkedDialog();
  assert.equal(await find("dialog .confirm-digest").innerText(),v1.digest);
  assert.equal(await find("#grid-head").innerText(),v2.digest);
  const text=await find("dialog").innerText();
  assert(text.includes("历史版 v1") && text.includes("最新版为 v"+v2.version) && text.includes("无前置任务"));
  assert.deepEqual(await changed("dialog"),["rates","epochs","priority"]);
}
async function variant({a,three},v1,v2) {
  step("pin historical version, preserve edits, refuse a stale head during review");
  await select("grid-version","1");
  await assertDetail(v1,1,v2);
  assert.equal(await gridField("seeds").inputValue(),"7, 19");
  await gridField("rates").fill("0.075");
  await gridField("epochs").fill("3");
  await gridField("priority").fill("0");
  await action("zone");
  assert.deepEqual(await changed("#grid-summary"),["rates","epochs","priority"]);
  await capture("variant");
  await find("#grid-version").selectOption("2");
  await find("dialog[open]").waitFor();
  await cancel();
  assert.equal(await find("#grid-version").inputValue(),"1");
  assert.equal(await gridField("priority").inputValue(),"0");
  const before=records();
  await variantDialog(v1,v2);
  await cancel();
  assert.deepEqual(records(),before);
  assert.equal(requests(apply).length,0);
  await variantDialog(v1,v2);
  const v3=fromGrid(three,v2);
  await accept();
  await find("dialog[open]").filter({hasText:"TEMPLATE_CHANGED"}).waitFor();
  await capture("changed");
  await cancel();
  assert.deepEqual(records(),before);
  assert.equal(requests(apply).length,1);
  await assertDetail(v1,1,v3);
  assert.equal(await gridField("rates").inputValue(),"0.075");
  assert.equal(await gridField("epochs").inputValue(),"3");
  await action("theme");
  await page.setViewportSize(mobile);
  await capture("variant-mobile");
  await variantDialog(v1,v3);
  await capture("confirm-mobile");
  await accept();
  await find("#review-search").waitFor();
  await ready();
  const draft=records()[0];
  assert.equal(draft.project,a.id);
  assert.equal(draft.state,"DRAFT");
  assert.equal(draft.review.status,"DRAFT");
  assert.equal(draft.review.intent,null);
  assert.equal(draft.after,null);
  assert(!draft.continuation);
  assert.deepEqual(draft.seeds,[7,19]);
  assert.deepEqual(draft.rates,[75]);
  assert.equal(draft.epochs,3);
  assert.equal(draft.priority,0);
  assert.deepEqual(draft.template,{id:v1.id,version:1,digest:v1.digest,head:v3.digest,changed:["rates","epochs","priority"]});
  const {request,...args}=requests(apply).at(-1);
  assert.match(request,/^[a-f0-9]{32}$/);
  assert.deepEqual(args,{template:v1.id,version:1,digest:v1.digest,head:v3.digest,rates:[75],epochs:3,priority:0});
  assert.deepEqual(await current(),[draft.id]);
  assert.equal(cli("tasks").items.length,1);
  return {draft,v3};
}

async function conflicting({four},draft,v3) {
  step("concurrent CLI appends and plan decisions never overwrite or create duplicates");
  await saveDialog(draft);
  await selectAppend(v3);
  const v4=fromGrid(four,v3);
  await accept();
  await find("dialog[open]").filter({hasText:"TEMPLATE_CHANGED"}).waitFor();
  await cancel();
  assert.equal(revisions(v3.id).length,4);
  assert.equal(requests(save).length,3);
  assert.deepEqual(latest(draft.id),draft);
  await saveDialog(draft);
  await selectAppend(v4);
  cli("review-request",...target(draft),"--intent","SWEEP");
  await accept();
  await find("dialog[open]").filter({hasText:"REVIEW_CHANGED"}).waitFor();
  await cancel();
  assert.equal(revisions(v3.id).length,4);
  assert.equal(requests(save).length,4);
  assert.equal(await state(draft.id),"REQUESTED");
  assert.deepEqual(latest(draft.id).template,draft.template);
  return v4;
}
async function runDraft(draft,v1,v3,v4) {
  step("review historical evidence, approve, then enqueue and train two real CPU jobs");
  await button(draft.id,"grid-origin").click();
  await find("dialog[open]").waitFor();
  const text=await find("dialog").innerText();
  assert(text.includes("v1") && text.includes("最新为 v3") && text.includes("最新为 v4"));
  assert.equal(await find('#dialog .hash[data-value="'+v1.digest+'"]').count(),1);
  assert.equal(await find('#dialog .hash[data-value="'+v3.digest+'"]').count(),1);
  await capture("origin-mobile");
  await cancel();
  const sent=latest(draft.id);
  await begin(sent);
  assert((await find("dialog").innerText()).includes("参数模板 · v1"));
  assert.equal(await find('#dialog .hash[data-value="'+v1.digest+'"]').count(),1);
  await accept();
  await ready();
  verifyRequest("approve",sent);
  const approved=latest(draft.id);
  assert.equal(approved.state,"APPROVED");
  assert.deepEqual(approved.template,draft.template);
  await begin(approved);
  await accept();
  await page.getByRole("heading",{level:1,name:"任务中心",exact:true}).waitFor();
  await ready();
  verifyRequest("enqueue",approved);
  const tasks=cli("tasks").items.filter(t=>t.plan===draft.id);
  assert.equal(tasks.length,2);
  assert.deepEqual(tasks.map(t=>t.seed).sort((a,b)=>a-b),[7,19]);
  for (const task of tasks) {
    const {task:t,points}=await done(task.id);
    assert.equal(t.epochs,3);
    assert.equal(t.priority,0);
    assert.equal(t.rate,75);
    assert.equal(t.after,null);
    assert.equal(points.length,3);
    assert(points.every((p,i)=>p.epoch===i+1 && Number.isFinite(p.loss)));
  }
  assert.equal(revisions(v1.id)[0].digest,v4.digest);
}
async function inspectLibrary({a,b,foreign},draft,v1,v4) {
  step("same name in separate projects, fresh source link and operator diagnostics");
  await library();
  await select("local-project",b.id);
  assert.equal(await find(".grid-library [data-template]").count(),1);
  assert.equal(await find(".grid-library [data-template]").getAttribute("data-template"),foreign.id);
  await select("local-project","");
  assert.equal(await find(".grid-library [data-template]").count(),2);
  await capture("library-mobile");
  step("select the prior revision, then reset edited parameters");
  await select("local-project",a.id);
  await find(".grid-library .run-link").click();
  await assertDetail(v4,4,v4);
  await find(".grid-history [data-action=grid-select]").first().press("Enter");
  await ready();
  await find('#grid-template[data-version="3"]').waitFor();
  assert.equal(await find("#grid-version").inputValue(),"3");
  await select("grid-version","1");
  await assertDetail(v1,1,v4);
  await gridField("rates").fill("0.2");
  await action("grid-reset");
  await find("dialog[open] #dialog-approve").click();
  await ready();
  assert.deepEqual(await changed("#grid-summary"),[]);
  await capture("history-mobile",".grid-history");
  step("diagnostics count retained templates without exposing private names");
  await nav("settings","服务与诊断");
  await action("diagnostics");
  await find("dialog[open] #diagnostic-data").waitFor({state:"attached"});
  const diagnostics=JSON.parse(await find("#diagnostic-data").textContent()).diagnostics;
  const d=diagnostics.storage;
  assert.deepEqual([d.templates,d.template_versions,d.template_limit,d.template_versions_limit],[2,5,128,1024]);
  const words=await find("dialog").innerText();
  assert(words.includes("2 / 128") && words.includes("5 / 1024") && words.includes("单份报告授权"));
  assert(!JSON.stringify(diagnostics).includes(title));
  assert(!JSON.stringify(diagnostics).includes(draft.id));
  await cancel();
}
async function restart(draft,v1,v4) {
  step("same root restart, read origin, create unmodified historical draft only");
  const full=revisions(v1.id);
  const tasks=cli("tasks").items;
  const initial=records();
  await page.close();
  stop();
  start();
  await pair();
  assert.deepEqual(revisions(v1.id),full);
  assert.deepEqual(records(),initial);
  await allPlans();
  assert.equal(await state(draft.id),"CONSUMED");
  await button(draft.id,"grid-origin").click();
  await find("dialog[open] #dialog-approve").click();
  await assertDetail(v1,1,v4);
  await capture("reopened");
  assert.deepEqual(await changed("#grid-summary"),[]);
  await find("#local-grid [type=submit]").click();
  await accept();
  await find("#review-search").waitFor();
  await ready();
  const plain=records()[0];
  assert.equal(plain.state,"DRAFT");
  assert.equal(plain.after,null);
  assert.deepEqual(plain.template.changed,[]);
  assert.equal(plain.template.head,v4.digest);
  assert.equal(plain.template.digest,v1.digest);
  assert.notEqual(plain.id,draft.id);
  assert.notEqual(plain.id,v1.plan);
  assert.deepEqual(cli("tasks").items,tasks);
  assert.deepEqual(revisions(v1.id),full);
  assert.equal(requests(save).length,4);
  assert.equal(requests(apply).length,3);
  assert.equal(requests("approve").length,1);
  assert.equal(requests("enqueue").length,1);
  assert.equal(requests("grant").length,0);
  assert.equal(requests("draft").length,0);
  await nav("new","新建实验");
  await find('.page-heading a[href="#grids"]').click();
  await find(".grid-library").waitFor();
  await ready();
  await capture("library");
  assert.deepEqual(issues,[]);
}

async function pagination({a,b,foreign},v4) {
  step("latest-only catalogue paging, long names and project filter on narrow layout");
  const peer=latest(foreign.plan);
  const added=[];
  for (let i=1;i<=12;i++) {
    const name=i===12?"T".repeat(48):"对照-"+i;
    added.unshift(cli(save,...target(peer),"--name",name).template.id);
  }
  const listed=()=>find(".grid-library [data-template]").evaluateAll(rows=>rows.map(row=>row.dataset.template));
  await page.setViewportSize(mobile);
  await select("local-project","");
  await action("reload");
  await ready();
  assert.deepEqual(await listed(),added);
  await width();
  await action("next");
  await ready();
  assert.deepEqual(await listed(),[v4.id,foreign.id]);
  assert(requests("templates").at(-1).before>0);
  assert(await find('[data-action="next"]').isDisabled());
  await action("previous");
  await ready();
  assert.deepEqual(await listed(),added);
  await action("next");
  await ready();
  await action("grid-first");
  await ready();
  assert.deepEqual(await listed(),added);
  assert(!("before" in requests("templates").at(-1)));
  await select("local-project",b.id);
  await action("next");
  await ready();
  assert.deepEqual(await listed(),[foreign.id]);
  await select("local-project",a.id);
  assert.deepEqual(await listed(),[v4.id]);
  assert(await find('[data-action="previous"]').isDisabled());
  await width();
  await nav("events","事件记录");
  await select("local-project","");
  const events=await find(".table-wrap").innerText();
  assert((events.match(/已保存参数模板/g) || []).length>=12);
  assert(!events.includes(title));
  assert(!events.includes("T".repeat(48)));
}

async function rejected(v1,v4) {
  step("nonzero learning rate precision, refresh edited input, reject excessive grid with no side effects");
  await library();
  await action("next");
  await ready();
  await find('.grid-library [data-template="'+v1.id+'"] .run-link').click();
  await assertDetail(v4,4,v4);
  const before=records(),seq=cursor();
  await gridField("rates").fill("0.0001");
  await action("reload");
  await ready();
  assert.equal(await gridField("rates").inputValue(),"0.0001");
  await find("#local-grid [type=submit]").click();
  await find("dialog[open]").filter({hasText:"INVALID_DECIMAL_LIST"}).waitFor();
  await page.keyboard.press("Escape");
  await ready();
  assert.equal(requests(apply).length,3);
  await gridField("seeds").fill("1,2,3,4,5,6,7,8");
  await gridField("rates").fill("0.01,0.02,0.03");
  assert((await find("#grid-summary").innerText()).includes("超过 16 个变体"));
  await find("#local-grid [type=submit]").click();
  await accept();
  await find("dialog[open]").filter({hasText:"INVALID_GRID"}).waitFor();
  await cancel();
  assert.equal(requests(apply).length,4);
  assert.equal(cursor(),seq);
  assert.deepEqual(records(),before);
  assert.equal(await gridField("rates").inputValue(),"0.01,0.02,0.03");
  assert.deepEqual(issues,[]);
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
  const v1=await first(fixtures);
  const v2=await second(fixtures,v1);
  const {draft,v3}=await variant(fixtures,v1,v2);
  const v4=await conflicting(fixtures,draft,v3);
  await runDraft(draft,v1,v3,v4);
  await inspectLibrary(fixtures,draft,v1,v4);
  await restart(draft,v1,v4);
  await pagination(fixtures,v4);
  await rejected(v1,v4);
  await page.close();
  stop();
  console.log("Verified 17 versions in 2 projects, 3 rejected stale writes, 3 CPU tasks, restart, paging and 390px.");
}
try {
  await main();
} catch (error) {
  console.error("Grid template failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-grid-templates\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-grid-templates-")) {
    rmSync(base,{recursive:true});
  }
}
