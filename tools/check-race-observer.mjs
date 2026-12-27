/** Pair Chromium and two real stdio observers to a disposable local CPU controller.
 * node tools/check-race-observer.mjs --source
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-race-observer.mjs --require-wheel
 */
import {strict as assert} from "node:assert";
import {spawn,spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {existsSync,mkdtempSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {createInterface} from "node:readline";
import {setTimeout as pause} from "node:timers/promises";
import {fileURLToPath,pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

import {browserOptions} from "./controller-releases.mjs";
const {source}=browserOptions(23);
const schema=8011;
const root=fileURLToPath(new URL("../src/",import.meta.url));
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
assert(!shots || (isAbsolute(shots) && existsSync(shots)));
const base=mkdtempSync(join(tmpdir(),"lm-observer-"));
const home=join(base,"观察 & 撤销");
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
const peers=[],projectName="单项学习率观察";
let intercept=null;
function step(label) {
  stage=label;
  console.log("Search observer · %s at %d ms",stage,Date.now()-since);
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

const command=name=>find('[data-action="'+name+'"]:visible').first();
const history=action=>actions.filter(a=>a.action===action).map(a=>a.args);
const detail=id=>cli("race","--race",id).race;
const grants=()=>cli("grants").grants;
const row=id=>find('[data-grant="'+id+'"]');
const search=id=>ready('.race[data-race="'+id+'"]');
const dialog=()=>find("#dialog[open]");
const duration=()=>find("#race-minutes");
const reference=r=>createHash("sha256").update(JSON.stringify(["race-observer-1",r.id,r.digest])).digest("hex");
const fields=(data,names)=>assert.deepEqual(Object.keys(data).sort(),names.split(" ").sort());

async function capture(name,selector) {
  if (selector) await find(selector).evaluate(node=>node.scrollIntoView({block:"center"}));
  const widths=await page.evaluate(()=>[
    ["document",document.documentElement.scrollWidth,innerWidth],
    ...[...document.querySelectorAll(".race-access,#race-share,.local-grant-report,dialog[open] .dialog-body,[data-grant]")]
      .map(el=>[el.tagName,el.scrollWidth,el.clientWidth])
  ].filter(([,actual,limit])=>actual>limit+1));
  if (widths.length) console.log("Overflow in %s",name,widths);
  assert.deepEqual(widths,[]);
  if (!shots) return;
  await page.waitForFunction(()=>getComputedStyle(document.getElementById("notice")).opacity==="0");
  await page.screenshot({path:join(shots,"race-observer-"+name+".png"),animations:"disabled"});
}

async function pair() {
  const {launcher}=cli("open","--no-browser");
  assert.match(launcher,/^research\/sessions\/open-[a-f0-9]{16}\.html$/);
  const uri=pathToFileURL(join(home,launcher)).href;
  page=await browser.newPage({viewport:desktop,locale:"zh-CN"});
  page.setDefaultTimeout(20000);
  page.on("pageerror",()=>issues.push("page"));
  page.on("dialog",async d=>{issues.push("dialog");await d.dismiss();});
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
      if (!["health","projects","tasks","plans","races","race","race-preview","race-start",
        "race-close","grants","grant","revoke","diagnostics"].includes(action)) {
        issues.push("unexpected-action");
        return route.abort();
      }
      actions.push({action,args});
      if (intercept?.action===action) {
        const run=intercept.run;
        intercept=null;
        return run(route);
      }
    }
    return route.continue();
  });
  await page.goto(uri,{waitUntil:"commit"});
  await ready();
  assert(!page.url().includes("pair="));
}

async function bounded(promise,ms=15000) {
  let timer;
  try {
    return await Promise.race([promise,new Promise((_,reject)=>{
      timer=setTimeout(()=>reject(new Error("Client deadline")),ms);
    })]);
  } finally {clearTimeout(timer);}
}

// Keep the same live client through progression and revocation. No model or test doubles.
class Observer {
  constructor(grant,race) {
    this.grant=grant;
    this.race=race;
    this.sequence=0;
    this.child=spawn(python,["-I","-B","-X","utf8",...entry,"controller","--home",home,"mcp","--grant",grant.id],
      {cwd:base,env,windowsHide:true,stdio:["pipe","pipe","ignore"]});
    this.child.stdin.on("error",()=>{this.failed=true;});
    this.exit=new Promise(resolve=>{
      this.child.once("error",()=>resolve(-1));
      this.child.once("close",code=>resolve(code));
    });
    this.lines=createInterface({input:this.child.stdout,crlfDelay:Infinity})[Symbol.asyncIterator]();
    peers.push(this);
  }
  async rpc(method,params={}) {
    const id=++this.sequence;
    assert(!this.failed && this.child.stdin.writable);
    this.child.stdin.write(JSON.stringify({jsonrpc:"2.0",id,method,params})+"\n");
    const {done,value}=await bounded(this.lines.next());
    assert(!done && Buffer.byteLength(value)<=65536);
    const reply=JSON.parse(value);
    assert.equal(reply.id,id);
    assert(!reply.error && reply.result);
    const r=this.race,raw=JSON.stringify(reply);
    assert(![home,projectName,r.project,r.id,r.digest,r.preview.controller,r.preview.runtime,r.preview.source,
      this.grant.id,...r.plans,...r.rounds.flatMap(round=>round.trials.map(t=>t.id))].some(x=>raw.includes(x)));
    return reply.result;
  }
  async initialize() {
    const protocolVersion="2025-11-25";
    const hello=await this.rpc("initialize",{protocolVersion,capabilities:{},clientInfo:{name:"local-observer",version:"1"}});
    assert.equal(hello.protocolVersion,protocolVersion);
    this.child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
    const {tools}=await this.rpc("tools/list");
    assert.deepEqual(tools.map(t=>t.name).sort(),["labmoor_controller_health",
      "labmoor_controller_race_curve","labmoor_controller_race_status"]);
    const health=await this.read("health");
    fields(health,"api target schema version role search_ref metric goal as_of expires source untrusted");
    assert.equal(health.role,"race");
    assert.equal(health.schema,schema);
    assert.equal(health.metric,this.race.metric);
    assert.equal(health.goal,this.race.target);
  }
  invoke(action,args={}) {
    return this.rpc("tools/call",{name:"labmoor_controller_"+action,arguments:args});
  }
  async read(action,args={}) {
    const response=await this.invoke(action,args);
    const result=response.structuredContent;
    assert(!response.isError && result?.untrusted);
    assert.deepEqual(result,JSON.parse(response.content[0].text));
    assert.equal(result.expires,this.grant.expires);
    assert.equal(result.source,"LOCAL_RECORDS");
    assert.equal((result.search || result.curve || result).search_ref,reference(this.race));
    return result;
  }
  async status(race) {
    this.race=race;
    const result=await this.read("race_status");
    fields(result,"search as_of expires source untrusted");
    const {evidence,...record}=result.search;
    assert.match(evidence,/^[a-f0-9]{64}$/);
    const {metric,target:goal,state,max_trials,max_work,used_trials,used_work,preview}=race;
    const rounds=race.rounds.map(({index,epochs,total,finished,completed_epochs,trials,decision})=>({
      index,epochs,total,finished,completed_epochs,trials:trials.map(({id,...trial})=>trial),decision
    }));
    assert.deepEqual(record,{format:"race-observer-1",search_ref:reference(race),metric,goal,state,
      direction:preview.direction,max_trials,max_work,used_trials,used_work,rounds});
  }
  async revoked() {
    const response=await this.invoke("race_status");
    assert(response.isError && !("structuredContent" in response));
    assert.deepEqual(response.content,[{type:"text",text:"GRANT_REVOKED"}]);
    assert.deepEqual((await this.rpc("tools/list")).tools,[]);
  }
  async close() {
    this.child.stdin.end();
    try {
      assert.equal(await bounded(this.exit),0);
    } catch (error) {
      if (this.child.pid && this.child.spawnfile===python && this.child.exitCode===null && this.child.signalCode===null) {
        this.child.kill();
        await bounded(this.exit,5000);
      }
      throw error;
    }
  }
}

async function approve(ack=true) {
  await dialog().waitFor();
  if (ack) {
    assert(await find("#dialog-approve").isDisabled());
    await find("#acknowledge").press("Space");
    assert(await find("#dialog-approve").isEnabled());
  }
  await find("#dialog-approve").press("Enter");
  await dialog().waitFor({state:"hidden"});
}

async function startTwice(project) {
  step("approve the same bounded preview twice, keep the two searches distinct");
  await find('nav a[href="#races"]').click();
  await ready("#race-form");
  const watches=[];
  for (let i=0;i<2;i++) {
    await find('#race-form [name="rates"]').fill("0.025,0.1");
    await find('#race-form [name="epochs"]').fill("2,5");
    await find('#race-form [name="target"]').fill("0");
    await find('#race-form [name="target"]').press("Enter");
    await ready("#race-review");
    await command("race-start").press("Enter");
    await approve();
    await ready('.race[data-state="ACTIVE"]');
    const r=detail(await find(".race").getAttribute("data-race"));
    assert.equal(r.project,project);
    assert.equal(r.target,0);
    assert.equal(r.rounds.length,1);
    assert.equal(r.rounds[0].decision.outcome,"WAIT");
    assert.equal(await find(".race-access dl code").first().innerText(),r.id);
    assert.equal(await find(".race-access dl code").last().innerText(),r.digest);
    watches.push(r);
    if (!i) {
      await find('main a[href="#races/'+project+'"]').press("Enter");
      await ready("#race-form");
    }
  }
  assert.equal(history("race-start").length,2);
  assert.equal(watches[0].digest,watches[1].digest);
  assert.notEqual(watches[0].id,watches[1].id);
  return watches;
}

async function review(r,minutes) {
  await search(r.id);
  await duration().fill(String(minutes));
  await duration().press("Enter");
  await dialog().waitFor();
  const label=await dialog().innerText();
  for (const term of [r.id,r.digest,r.project,"仅限本次搜索","后续获准","验证损失 ≤ 0",minutes+" 分钟","300 秒"]) {
    assert(label.includes(term));
  }
  assert(await find("#dialog-approve").isDisabled());
}

async function checks(a,b) {
  step("keyboard, deadline bounds, cancel, edited duration and hash changes during confirmation");
  await capture("desktop",".race-access");
  for (const value of ["0","1441","2.5",""]) {
    await duration().fill(value);
    await find("#race-share-review").press("Enter");
    assert.equal(await duration().evaluate(input=>input.validity.valid),false);
    assert.equal(await dialog().count(),0);
  }
  await duration().fill("27");
  await command("follow").click();
  await ready(".local-tracking");
  const refresh=page.waitForResponse(r=>new URL(r.url()).pathname==="/v1/action" &&
    r.request().postDataJSON().action==="race");
  await refresh;
  await search(b.id);
  assert.equal(await duration().inputValue(),"27");
  await command("follow").click();
  await search(b.id);
  await review(b,1);
  await capture("confirm");
  await page.keyboard.press("Escape");
  await search(b.id);
  assert.equal(await duration().inputValue(),"1");
  await review(b,3);
  await duration().evaluate(el=>{el.value="4";});
  await approve();
  await search(b.id);
  await review(b,1440);
  await page.evaluate(key=>{location.hash="race/"+key;},a.id);
  await search(a.id);
  assert.equal(await duration().inputValue(),"15");
  assert.equal(await dialog().count(),0);
  assert.equal(history("grant").length,0);
  assert.deepEqual(grants(),[]);
}

async function issue(r,minutes) {
  const count=history("grant").length;
  await review(r,minutes);
  await approve();
  await ready('#grant-list [data-role="race"]');
  const sent=history("grant").at(-1);
  assert.equal(history("grant").length,count+1);
  assert.match(sent.request,/^[a-f0-9]{32}$/);
  assert.deepEqual(sent,{role:"race",project:r.project,digest:r.digest,race:r.id,seconds:minutes*60,request:sent.request});
  const [grant]=grants();
  fields(grant,"id project role expires revoked search");
  assert.equal(grant.role,"race");
  assert.equal(grant.project,r.project);
  assert.equal(grant.revoked,null);
  assert.deepEqual(grant.search,{race:r.id,digest:r.digest});
  assert.equal(await page.evaluate(()=>document.activeElement.dataset.grant),grant.id);
  assert.equal(await find('#delegate option[value="race"]').count(),0);
  const item=row(grant.id);
  assert.match(await item.innerText(),/单次搜索观察/);
  assert.equal(await item.locator("time").getAttribute("datetime"),grant.expires);
  for (const ref of [grant.id,r.id,r.digest]) {
    assert.equal(await item.locator('[data-action="copy"][data-value="'+ref+'"]').count(),1);
  }
  assert.equal(await item.locator('a[href="#race/'+r.id+'"]').count(),1);
  const client=new Observer(grant,r);
  await client.initialize();
  await client.status(r);
  return client;
}

async function revoke(client,checkCancel=false) {
  const {grant,race}=client,item=row(grant.id),count=history("revoke").length;
  const button=item.locator('[data-action="revoke"]');
  await button.press("Enter");
  await dialog().waitFor();
  const label=await dialog().innerText();
  for (const term of [grant.id,race.id,race.digest,"不停止搜索","其他授权"]) assert(label.includes(term));
  if (checkCancel) {
    await capture("revoke-mobile");
    await page.keyboard.press("Escape");
    await ready("#grant-list");
    assert.equal(history("revoke").length,count);
    await client.status(race);
    await button.press("Enter");
  }
  await approve(false);
  await ready("#grant-list");
  assert.equal(history("revoke").length,count+1);
  const args=history("revoke").at(-1);
  assert.deepEqual(args,{grant:grant.id,request:args.request});
  assert.equal(await button.count(),0);
  assert.equal(await page.evaluate(()=>document.activeElement.dataset.grant),grant.id);
  assert.match(await item.innerText(),/已撤销/);
  await client.revoked();
}

async function grantDetails(client) {
  const {race:r,grant:g}=client;
  await row(g.id).locator('a[href="#race/'+r.id+'"]').press("Enter");
  await search(r.id);
  assert.equal(await find(".race-access dl code").last().innerText(),r.digest);
}
async function agentList() {
  await find('.race-access a[href="#agents"]').press("Enter");
  await ready("#grant-list");
}
async function navigate(id) {
  await page.evaluate(key=>{location.hash="race/"+key;},id);
  await search(id);
}
async function diagnostics(count) {
  if (await find("#menu-open").isVisible()) await command("menu").click();
  await find('nav a[href="#settings"]').click();
  await ready('[data-action="diagnostics"]');
  await command("diagnostics").press("Enter");
  await dialog().waitFor();
  const item=dialog().locator(".facts > div").filter({hasText:"单次搜索观察授权"});
  assert.equal(await item.locator("dd").innerText(),count+" 份有效");
  await page.keyboard.press("Escape");
  await ready();
}

async function advance(client,other) {
  step("follow promotion and a paged curve through an already-open stdio client");
  assert.equal(cli("resume").mode,"RUNNING");
  let full,second;
  const deadline=Date.now()+100000;
  do {
    const races=cli("races","--project",client.race.project).items;
    if (races.every(r=>r.state!=="ACTIVE") && cli("tasks").items.every(t=>t.state==="SUCCEEDED")) break;
    assert(Date.now()<deadline);
    await pause(350);
  } while (true);
  full=detail(client.race.id);
  second=detail(other.race.id);
  assert.equal(full.state,"COMPLETE");
  assert.equal(second.state,"CLOSED");
  assert.deepEqual(full.rounds.map(r=>r.decision.outcome),["PROMOTE","COMPLETE"]);
  assert.equal(second.rounds.length,1);
  await client.status(full);
  await other.status(second);
  const selected=full.rounds[1].trials[0];
  const query={index:2,seed:selected.seed,rate:selected.rate};
  const first=(await client.read("race_curve",{...query,limit:2})).curve;
  assert.equal(first.next,2);
  const final=(await client.read("race_curve",{...query,after:first.next})).curve;
  fields(final,"index seed rate metric search_ref points next");
  assert.equal(final.next,null);
  const actual=cli("task","--task",selected.id).points;
  assert.deepEqual([...first.points,...final.points],actual.map(p=>({epoch:p.epoch,value:p[full.metric]})));
  const denied=await other.invoke("race_curve",query);
  assert(denied.isError);
  assert.deepEqual(denied.content,[{type:"text",text:"INVALID_REQUEST"}]);
}

async function blocked(code) {
  await find("#shell:not([aria-busy]) #local-warning .bad").waitFor();
  assert((await find("#local-warning").innerText()).includes(code));
  assert.equal(intercept,null);
}
function dropReply(action) {
  intercept={action,run:async route=>{
    const response=await route.fetch({maxRedirects:0});
    assert(response.ok());
    await response.dispose();
    return route.abort();
  }};
}
async function missingReceipt(r) {
  step("drop actual issue and revoke responses after commit without replaying either write");
  const keep=history("grant").length;
  await review(r,8);
  dropReply("grant");
  await approve();
  await blocked("CONNECTION_LOST");
  assert.match(await find("#local-warning").innerText(),/勿重复签发/);
  assert(await find("#race-share-review").isDisabled());
  await find('#local-warning [data-action="reload"]').click();
  await ready(".race-grant-pending");
  assert.equal(await find("#race-share").count(),0);
  assert(await command("race-close").isEnabled());
  await command("race-close").press("Enter");
  await dialog().waitFor();
  assert(await find("#dialog-approve").isDisabled());
  await page.keyboard.press("Escape");
  await ready(".race-grant-pending");
  assert.equal(history("race-close").length,0);
  assert((await find(".race-grant-pending").innerText()).includes(history("grant").at(-1).request));
  assert.equal(history("grant").length,keep+1);
  await agentList();
  const [g]=grants();
  assert.equal(g.search.race,r.id);
  assert.equal(g.revoked,null);
  const count=history("revoke").length;
  await row(g.id).locator('[data-action="revoke"]').press("Enter");
  dropReply("revoke");
  await approve(false);
  await blocked("CONNECTION_LOST");
  await find('#local-warning [data-action="reload"]').click();
  await ready("#grant-list");
  assert.match(await row(g.id).innerText(),/已撤销/);
  assert.equal(history("revoke").length,count+1);
  await grantDetails({race:r,grant:g});
  assert.equal(await find("#race-share").count(),0);
  await command("race-grant-checked").press("Enter");
  await approve();
  await ready("#race-share");
  assert.equal(history("grant").length,keep+1);
  assert.equal(await page.evaluate(()=>document.activeElement.id),"race-minutes");
}
async function alteredRead(action,mutate) {
  intercept={action,run:async route=>{
    const response=await route.fetch({maxRedirects:0});
    assert(response.ok());
    const json=await response.json();
    mutate(json.result);
    await route.fulfill({response,json});
    await response.dispose();
  }};
  await command("reload").click();
}
async function guardrails() {
  step("inject missing capability, older schema and contradictory read responses");
  const count=history("grant").length;
  await alteredRead("health",h=>{h.features=h.features.filter(f=>f!=="race-observer-1");});
  await ready(".race-progress");
  assert.equal(await find(".race-access").count(),0);
  await alteredRead("health",h=>{h.schema=8010;});
  await ready(".race-progress");
  assert.equal(await find(".race-access").count(),0);
  await command("reload").click();
  await ready("#race-share");
  await agentList();
  await alteredRead("grants",reply=>{reply.grants[0].watch={};});
  await blocked("GRANT_CHANGED");
  assert.equal(history("grant").length,count);
  await find('#local-warning [data-action="reload"]').click();
  await ready("#grant-list");
}

async function exercise(project) {
  const [a,b]=await startTwice(project);
  await checks(a,b);
  await missingReceipt(a);
  step("grant only the first search and inspect the second as a closed historical search");
  const first=await issue(a,15);
  const empty=await first.read("race_curve",{index:1,seed:7,rate:25});
  assert.deepEqual(empty.curve.points,[]);
  await capture("grants",'[data-grant="'+first.grant.id+'"]');
  await grantDetails(first);
  await navigate(b.id);
  await command("race-close").press("Enter");
  await approve();
  await ready('.race[data-state="CLOSED"]');
  const closed=detail(b.id);
  assert.equal(closed.state,"CLOSED");
  assert.deepEqual(closed.rounds,b.rounds);
  await page.setViewportSize(mobile);
  await command("menu").click();
  await command("theme").click();
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("html").getAttribute("data-theme"),"dark");
  await capture("mobile",".race-access");
  await review(closed,1440);
  await capture("confirm-mobile");
  await page.keyboard.press("Escape");
  await search(closed.id);
  const second=await issue(closed,1440);
  assert.notEqual(reference(first.race),reference(second.race));
  await capture("grants-mobile",'[data-grant="'+second.grant.id+'"]');
  await diagnostics(2);
  await navigate(a.id);
  await page.reload();
  await search(a.id);
  await advance(first,second);
  await command("reload").click();
  await ready('.race[data-state="COMPLETE"]');
  await agentList();
  step("cancel a revocation, then revoke one reference without affecting the other");
  await revoke(second,true);
  await first.status(first.race);
  await revoke(first);
  await diagnostics(0);
  await page.setViewportSize(desktop);
  await navigate(first.race.id);
  await guardrails();
  assert.equal(history("race-start").length,2);
  assert.equal(history("race-close").length,1);
  assert.equal(history("grant").length,3);
  assert.equal(history("revoke").length,3);
  const writes=actions.filter(a=>a.args.request);
  assert.equal(new Set(writes.map(w=>w.args.request)).size,writes.length);
  assert(grants().every(g=>g.revoked));
  assert.deepEqual(detail(a.id),first.race);
  assert.deepEqual(detail(b.id),second.race);
  assert.deepEqual(issues,[]);
}

try {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  assert.equal(cli("pause").mode,"PAUSED");
  const project=cli("register","--name",projectName).project.id;
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  await pair();
  await exercise(project);
  await page.close();
} catch (error) {
  console.error("Search observer failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-race-observer\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  for (const peer of peers) {
    try {await peer.close();} catch {console.error("Stdio exit not verified");process.exitCode=1;}
  }
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-observer-")) {
    rmSync(base,{recursive:true});
  }
}
if (!process.exitCode) console.log("Search observer passed · desktop, 390px, two stdio clients, promotion, curves, grants and revocation.");
