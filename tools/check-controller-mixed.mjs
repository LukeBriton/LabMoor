/** One disposable controller, browser operator and independent stdio clients.
 * node tools/check-controller-mixed.mjs --source [--expiry]
 * LABMOOR_TEST_PYTHON=/installed/python node tools/check-controller-mixed.mjs --require-wheel
 * Add --dev9 through --dev15 for older releases.
 */
import {strict as assert} from "node:assert";
import {spawn,spawnSync} from "node:child_process";
import {randomBytes} from "node:crypto";
import {existsSync,mkdtempSync,readFileSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {createInterface} from "node:readline";
import {setTimeout as pause} from "node:timers/promises";
import {fileURLToPath,pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

const options=process.argv.slice(2);
const older=options.filter(x=>["--dev9","--dev10","--dev11","--dev12","--dev13","--dev14","--dev15"].includes(x));
assert(older.length<=1);
const dev9=older[0]==="--dev9";
const schema=dev9?8003:older[0]==="--dev10"?8004:older[0]==="--dev11" || older[0]==="--dev12"?8005:older[0]==="--dev15"?8007:older.length?8006:8008;
const source=options.includes("--source"),expiry=options.includes("--expiry");
const wheel=options.includes("--require-wheel");
if (source===wheel || options.some(x=>!["--source","--require-wheel","--expiry",...older].includes(x))) {
  console.error("Choose --source or --require-wheel and optionally --expiry");
  process.exit(2);
}
const checkout=fileURLToPath(new URL("../src/",import.meta.url));
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
if (!isAbsolute(python) || !existsSync(python)) {
  console.error("Set LABMOOR_TEST_PYTHON to the absolute path of a trusted Python executable.");
  process.exit(2);
}
const base=mkdtempSync(join(tmpdir(),"lm-mixed-"));
const home=join(base,"本地 & CPU");
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,
  TEMP:base,TMP:base,TMPDIR:base,LC_ALL:"C.UTF-8"});
const prefix=["-I","-B","-X","utf8"];
const entry=source?["-c","import sys;sys.path.insert(0,sys.argv.pop(1));"+
  "from labmoor.cli import main;sys.exit(main())",checkout]:["-m","labmoor"];
const control=[...entry,"controller","--home",home];
const execution={cwd:base,env,windowsHide:true};
const names=["混合审批实验","隔离对照"];
const hidden=[...names,home,base];
const request=()=>randomBytes(16).toString("hex");
const initial=72,extended=128;
const peers=[];
let stage="isolation",browser,started=false,opening=false,pairs=0;
let browserIssues=0;
const since=Date.now();
function step(label) {
  stage=label;
  console.log("Mixed clients · %s at %d ms",stage,Date.now()-since);
}

function run(args,input) {
  const response=spawnSync(python,[...prefix,...args],{
    ...execution,timeout:45000,encoding:"utf8",input,stdio:["pipe","pipe","pipe"],maxBuffer:262144
  });
  assert.equal(response.status,0);
  return JSON.parse(response.stdout);
}
function cli(...args) {
  const result=run([...control,...args]);
  assert.equal(result.ok,true);
  return result;
}
function pythonCheck(program,data) {
  return run(["-c","import json,sys\n"+(source?"sys.path.insert(0,sys.argv.pop(1))\n":"")+
    program,...(source?[checkout]:[])],JSON.stringify(data));
}
function identity() {
  return pythonCheck(String.raw`
from pathlib import Path
from importlib import metadata
from labmoor import __version__,capabilities
from labmoor.controller import identity,SCHEMA
import labmoor
source=json.load(sys.stdin)
file=Path(labmoor.__file__).resolve()
edition=capabilities.edition()
assert sys.flags.isolated and sys.flags.dont_write_bytecode and SCHEMA==${schema}
if source:
    assert file==(Path(source)/"labmoor"/"__init__.py").resolve() and edition=="development"
else:
    dist=metadata.distribution("labmoor")
    assert dist.version==__version__ and edition=="candidate" and dist.read_text("WHEEL")
    assert file==Path(dist.locate_file("labmoor/__init__.py")).resolve()
    assert file.is_relative_to(Path(sys.prefix).resolve())
print(json.dumps(dict(edition=edition,version=__version__,build=identity.build())))
`,source?checkout:null);
}
function checkSignedReplay(key,grid,plan) {
  const result=pythonCheck(String.raw`
from pathlib import Path
from labmoor.controller import client
home,key,grid,plan=json.load(sys.stdin)
value=client.call(Path(home),"draft",dict(grid,project=plan["project"]),grant=key)["plan"]
assert value["id"]==plan["id"] and value["digest"]==plan["digest"]
assert "runtime" not in value and "continuation" not in value
print(json.dumps(True))
`,[home,key,grid,plan]);
  assert(result);
}
function checkSigned(key,child,report,review) {
  // The typed local client must enforce delegated access independently of the stdio adapter.
  const result=pythonCheck(String.raw`
from pathlib import Path
from labmoor.controller import client,identity
from labmoor.private import Problem
home,key,child,report,review=json.load(sys.stdin)
def call(action,args):
    return client.call(Path(home),action,args,grant=key)
for action,args in [
    ("report",dict(report=report)),("reports",{}),("report-export",dict(report=report)),
    ("report-series",dict(report=report,task=child)),("report-save",dict(tasks=[child])),
    ("continuation",dict(task=child,epochs=150)),("approve",review),("resume",{}),("open",{}),
    ("schedule",dict(task=child,revision=0,priority=2,held=True)),
    ("report-paired",dict(report=report,epochs=72,baseline=40,candidate=50)),
]:
    try:
        call(action,dict(args,request=identity.new_id()) if action in
             ("report-save","continuation","approve","resume","schedule") else args)
    except Problem as exc:
        assert exc.code=="PERMISSION_DENIED"
    else:
        raise AssertionError
for action,args in [("plans",{}),("tasks",{}),("task",dict(task=child)),("events",{})]:
    value=call(action,args)
    raw=json.dumps(value)
    assert report not in raw and all('"'+name+'"' not in raw for name in
        ("continuation","runtime","continuation_reason","can_continue","dispatch"))
print(json.dumps(True))
`,[home,key,child,report,review]);
  assert(result);
}
async function bounded(promise,ms=15000) {
  let timer;
  try {
    return await Promise.race([promise,new Promise((_,reject)=>{
      timer=setTimeout(()=>reject(new Error("Deadline")),ms);
    })]);
  } finally {clearTimeout(timer);}
}
function projection(data) {
  if (typeof data==="string") {
    assert(!hidden.some(value=>data.includes(value)||data.includes(value.replaceAll("\\","/"))));
  }
  if (!data || typeof data!=="object") return;
  for (const [k,v] of Object.entries(data)) {
    assert(!["actor","runtime","continuation","continuation_reason","can_continue",
      "subject","grant","report_id","controller","instance"].includes(k));
    projection(v);
  }
}
class Peer {
  constructor(grant,modern,other) {
    this.grant=grant;
    this.modern=modern;
    this.other=other;
    this.seq=0;
    this.child=spawn(python,[...prefix,...control,"mcp","--grant",grant.id],
      {...execution,stdio:["pipe","pipe","ignore"]});
    this.child.stdin.on("error",()=>{this.failed=true;});
    this.exit=new Promise(resolve=>{
      this.child.once("error",()=>resolve(-1));
      this.child.once("close",code=>resolve(code));
    });
    this.lines=createInterface({input:this.child.stdout,crlfDelay:Infinity})[Symbol.asyncIterator]();
    peers.push(this);
  }
  async rpc(method,params={}) {
    const id=++this.seq;
    if (this.modern) params={...params,_meta:{
      "io.modelcontextprotocol/protocolVersion":"2026-07-28",
      "io.modelcontextprotocol/clientCapabilities":{}
    }};
    assert(!this.failed && this.child.stdin.writable);
    this.child.stdin.write(JSON.stringify({jsonrpc:"2.0",id,method,params})+"\n");
    const line=await bounded(this.lines.next());
    assert(!line.done && Buffer.byteLength(line.value)<65536);
    const reply=JSON.parse(line.value);
    assert.equal(reply.id,id);
    assert(!reply.error && reply.result);
    const raw=JSON.stringify(reply);
    assert(![...hidden,this.other].some(value=>raw.includes(value)));
    if (this.modern) assert.equal(reply.result.resultType,"complete");
    return reply.result;
  }
  async initialize() {
    if (this.modern) {
      const discovered=await this.rpc("server/discover");
      assert(discovered.supportedVersions.includes("2026-07-28"));
    } else {
      const protocolVersion="2025-11-25";
      const hello=await this.rpc("initialize",{protocolVersion,
        clientInfo:{name:"isolated-mixed",version:"1"},capabilities:{}});
      assert.equal(hello.protocolVersion,protocolVersion);
      assert.equal(hello.serverInfo.name,"labmoor-controller");
      this.child.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n');
    }
    const allowed=["health","projects","plans","tasks","task","events","compare"];
    if (this.grant.role==="execute") allowed.push("draft","enqueue");
    if (this.grant.role==="execute" && schema>=8007) allowed.push("request_review");
    if (this.grant.role==="submit") allowed.push("enqueue");
    const {tools}=await this.rpc("tools/list");
    assert.deepEqual(tools.map(t=>t.name).sort(),allowed.map(k=>"labmoor_controller_"+k).sort());
    const projects=(await this.read("projects")).projects;
    assert.deepEqual(projects.map(p=>p.id),[this.grant.project]);
  }
  invoke(verb,args={}) {
    return this.rpc("tools/call",{name:"labmoor_controller_"+verb,arguments:args});
  }
  async read(verb,args={}) {
    return success(await this.invoke(verb,args));
  }
  async deny(verb,reason,args={}) {
    denied(await this.invoke(verb,args),reason);
  }
  async close() {
    this.child.stdin.end();
    try {
      assert.equal(await bounded(this.exit,30000),0);
    } catch (error) {
      // Only our own still-unreaped child handle can be closed here. Never signal the service.
      if (this.child.pid && this.child.spawnfile===python &&
          this.child.exitCode===null && this.child.signalCode===null) {
        this.child.kill();
        await bounded(this.exit,5000);
      }
      throw error;
    }
  }
}
function denied(reply,reason) {
  assert(reply.isError && !("structuredContent" in reply));
  assert.deepEqual(reply.content,[{type:"text",text:reason}]);
}
function success(reply) {
  assert(!reply.isError && reply.structuredContent?.untrusted);
  assert.deepEqual(reply.structuredContent,JSON.parse(reply.content[0].text));
  projection(reply.structuredContent);
  return reply.structuredContent;
}

async function ready(page) {
  await page.locator("#shell:not([aria-busy]) .local-workspace").waitFor();
  assert.equal(await page.locator("#local-warning:not(:empty)").count(),0);
}
async function paired(instance) {
  const {launcher}=cli("open","--no-browser");
  assert.match(launcher,/^research\/sessions\/open-[a-f0-9]{16}\.html$/);
  const link=pathToFileURL(join(home,launcher)).href;
  const runtime=JSON.parse(readFileSync(join(home,"runtime.json"),"utf8"));
  assert.equal(runtime.instance,instance);
  const origin="http://127.0.0.1:"+runtime.port;
  const page=await browser.newPage({locale:"zh-CN",viewport:{width:1440,height:980}});
  page.setDefaultTimeout(15000);
  page.on("pageerror",()=>browserIssues++);
  page.on("dialog",async dialog=>{browserIssues++;await dialog.dismiss();});
  await page.context().route("**/*",route=>{
    const url=new URL(route.request().url());
    if (url.href===link || url.origin===origin) return route.continue();
    browserIssues++;
    return route.abort();
  });
  await page.goto(link,{waitUntil:"commit"});
  await ready(page);
  assert.equal(new URL(page.url()).origin,origin);
  assert(!page.url().includes("pair="));
  pairs++;
  return page;
}
const button=(page,name,id)=>page.locator('button[data-action="'+name+'"]'+
  (id?'[data-value="'+id+'"]':"")+":visible").first();
const act=(page,name,id)=>button(page,name,id).click();
const heading=(page,name)=>page.getByRole("heading",{level:1,name,exact:true}).waitFor();
async function go(page,section,title) {
  await page.locator('nav a[href="#'+section+'"]').click();
  await heading(page,title);
  await ready(page);
}
async function confirm(page,ack=false) {
  await page.locator("dialog[open]").waitFor();
  if (ack) {
    assert(await page.locator("#dialog-approve").isDisabled());
    await page.locator("#acknowledge").check();
  }
  await page.locator("#dialog-approve").click();
  await ready(page);
}
async function review(page,plan) {
  await act(page,"inspect-plan",plan.id);
  assert.equal(await page.locator("dialog[open] .confirm-digest").innerText(),plan.digest);
  assert.equal(await page.locator("dialog tbody tr").count(),plan.seeds.length*plan.rates.length);
}
function grant(project,role,seconds=600) {
  const result=cli("grant","--project",project,"--role",role,"--seconds",String(seconds)).grant;
  assert.equal(result.project,project);
  hidden.push(result.id);
  return result;
}
async function competition(page,clients,outsider) {
  const [author,other]=clients;
  const grid={request:request(),seeds:[4,9],rates:[50],epochs:initial};
  await outsider.deny("draft","NOT_SHARED",grid);
  await author.deny("draft","INVALID_ARGUMENTS",{...grid,project:outsider.grant.project});
  const {plan}=await author.read("draft",grid);
  assert.equal(plan.state,"DRAFT");
  assert.deepEqual((await author.read("draft",grid)).plan,plan);
  checkSignedReplay(author.grant.id,grid,plan);
  await author.deny("draft","REQUEST_CONFLICT",{...grid,epochs:3});
  const exact={plan:plan.id,digest:plan.digest};
  await other.deny("approve","NOT_SHARED",exact);
  await other.deny("enqueue","APPROVAL_REQUIRED",{...exact,request:request()});
  assert.equal((await outsider.read("plans")).items.length,0);
  await go(page,"plans","草稿与审批");
  await review(page,plan);
  assert((await page.locator("dialog[open]").innerText()).includes(author.grant.id));
  await confirm(page,true);
  const approved=(await other.read("plans")).items[0];
  assert.equal(approved.state,"APPROVED");
  assert.equal(approved.digest,exact.digest);
  const calls=clients.map(()=>({...exact,request:request()}));
  const replies=await Promise.all(clients.map((p,i)=>p.invoke("enqueue",calls[i])));
  const winner=replies.findIndex(answer=>!answer.isError);
  assert(winner>=0);
  denied(replies[1-winner],"ALREADY_CONSUMED");
  const {tasks}=success(replies[winner]);
  assert.equal(tasks.length,2);
  assert(tasks.every(t=>t.state==="QUEUED" && t.plan===plan.id));
  assert.equal(new Set(tasks.map(t=>t.id)).size,2);
  assert.deepEqual((await clients[winner].read("enqueue",calls[winner])).tasks,tasks);
  await outsider.deny("task","UNKNOWN_TASK",{task:tasks[0].id});
  assert.equal((await outsider.read("tasks")).items.length,0);
  await go(page,"tasks","任务中心");
  assert.equal(await page.locator('[data-job] [title="WAITING"]').count(),2);
  return {winner:clients[winner],remaining:clients[1-winner],tasks,replay:calls[winner]};
}

async function measured(peer,ids) {
  const deadline=Date.now()+60000;
  let progress=false;
  while (Date.now()<deadline) {
    const {items}=await peer.read("tasks");
    const rows=items.filter(t=>ids.includes(t.id));
    assert.equal(rows.length,ids.length);
    assert(rows.every(t=>["RUNNING","SUCCEEDED","QUEUED"].includes(t.state)));
    progress ||= rows.some(t=>t.state==="RUNNING" && t.epoch>0 && t.epoch<t.epochs);
    if (rows.every(t=>t.state==="SUCCEEDED")) return progress;
    await pause(110);
  }
  throw new Error("Training did not settle");
}
async function trace(peer,task,epochs) {
  let after=0,frame;
  const points=[];
  do {
    frame=await peer.read("task",{task,after,limit:40});
    assert.equal(frame.task.id,task);
    assert.equal(frame.task.state,"SUCCEEDED");
    points.push(...frame.points);
    after=frame.next;
    assert(after===null || (after===points.length && after<=epochs));
  } while (after!==null);
  assert.equal(points.length,epochs);
  assert(points.every((p,i)=>p.epoch===i+1));
  assert.deepEqual(frame.task.metrics,points.at(-1));
  return {task:frame.task,points,checkpoint:frame.checkpoint};
}
async function history(peer,ids) {
  let after=0;
  const all=[];
  do {
    const page=await peer.read("events",{after,limit:40});
    for (const item of page.items) {
      assert.equal(item.project,peer.grant.project);
      assert(item.seq>after);
      after=item.seq;
      all.push(item);
    }
    assert.equal(page.next,after);
    if (!page.more) break;
    assert(page.items.length && all.length<1000);
  } while (true);
  assert.equal(all.filter(x=>x.kind==="CONSUMED").length,2);
  assert.equal(all.filter(x=>x.kind==="REVOKED").length,1);
  for (const [i,id] of ids.entries()) {
    const rows=all.filter(event=>event.task===id);
    assert.deepEqual(rows.filter(x=>x.kind==="TASK").map(x=>x.state),
      ["QUEUED","RUNNING","SUCCEEDED"]);
    assert.equal(rows.filter(x=>x.kind==="PROGRESS").length,i===2?extended:initial);
  }
  return all.length;
}
async function resume(page,peer,ids) {
  await go(page,"settings","服务与诊断");
  await act(page,"resume");
  await confirm(page);
  const [live]=await Promise.all([measured(peer,ids),(async()=>{
    await go(page,"tasks","任务中心");
    await act(page,"follow");
    await ready(page);
    for (const id of ids) {
      await page.locator('[data-job="'+id+'"] [title="SUCCEEDED"]').waitFor({timeout:60000});
    }
    await ready(page);
  })()]);
  assert(live);
}
async function archive(page,peer,parent) {
  await page.locator('[data-job="'+parent.task.id+'"] .run-link').click();
  await heading(page,"任务详情");
  await ready(page);
  assert.equal(await page.locator(".sample-table tbody tr").count(),initial);
  await act(page,"save-task");
  await confirm(page);
  await heading(page,"报告详情");
  const hash=new URL(page.url()).hash;
  assert.match(hash,/^#report\/[0-9a-f]{32}$/);
  const report=hash.slice("#report/".length);
  hidden.push(report);
  assert.equal(cli("reports").items[0].id,report);
  for (const action of ["reports","report_save","report","report_series","report_export",
    "continuation","cancel","stop"]) {
    await peer.deny(action,"NOT_SHARED");
  }
  await page.locator('[data-record="'+parent.task.id+'"] a[href^="#task/"]').click();
  await heading(page,"任务详情");
  await ready(page);
  return report;
}
async function continuation(page,peer,parent,report) {
  await act(page,"continue-task");
  await page.locator("#continue-epochs").fill(String(extended));
  await confirm(page);
  await heading(page,"草稿与审批");
  await ready(page);
  const plan=(await peer.read("plans")).items[0];
  assert.equal(plan.epochs,extended);
  assert.equal(plan.state,"DRAFT");
  await review(page,plan);
  for (const value of [parent.task.id,parent.task.run,parent.task.attempt,parent.checkpoint]) {
    assert.equal(await page.locator('dialog .local-lineage .hash[title="'+value+'"]').count(),1);
  }
  await confirm(page,true);
  const exact={plan:plan.id,digest:plan.digest};
  await peer.deny("enqueue","PERMISSION_DENIED",{...exact,request:request()});
  await review(page,plan);
  await confirm(page,true);
  await heading(page,"任务中心");
  const child=(await peer.read("tasks")).items.find(t=>t.plan===plan.id);
  assert(child && child.state==="QUEUED" && child.attempt!==parent.task.attempt);
  const controlView=cli("task","--task",child.id);
  assert.equal(controlView.task.continuation.task,parent.task.id);
  const scoped=JSON.stringify(await peer.read("task",{task:child.id}));
  for (const value of [parent.task.id,parent.task.run,parent.task.attempt,parent.checkpoint]) {
    assert(!scoped.includes(value));
  }
  checkSigned(peer.grant.id,child.id,report,exact);
  await resume(page,peer,[child.id]);
  const complete=await trace(peer,child.id,extended);
  assert.deepEqual(complete.points.slice(0,initial),parent.points);
  assert.notEqual(complete.checkpoint,parent.checkpoint);
  await page.locator('[data-job="'+child.id+'"] .run-link').click();
  await heading(page,"任务详情");
  await ready(page);
  assert.equal(await page.locator(".sample-table tbody .local-inherited").count(),initial);
  return child.id;
}
async function boundGrant(page,existing,other,report) {
  step("delegate just one approval from the workbench to an independent fourth client");
  assert.equal(cli("pause").mode,"PAUSED");
  const make=async seed=>(await existing.read("draft",{
    request:request(),seeds:[seed],rates:[30],epochs:initial
  })).plan;
  const bad=await make(22), selected=await make(23);
  await go(page,"plans","草稿与审批");
  for (const plan of [bad,selected]) {
    assert.equal(await button(page,"permit-plan",plan.id).count(),0);
    await review(page,plan);
    await confirm(page,true);
    assert.equal(await button(page,"permit-plan",plan.id).count(),1);
  }
  const before=cli("grants").grants;
  await act(page,"permit-plan",selected.id);
  assert.equal(await page.locator("dialog[open] .confirm-digest").innerText(),selected.digest);
  await page.keyboard.press("Escape");
  await ready(page);
  assert.deepEqual(cli("grants").grants,before);
  await act(page,"permit-plan",selected.id);
  assert((await page.locator("dialog[open]").innerText()).includes("整个项目"));
  await confirm(page,true);
  await heading(page,"Agent 授权");
  await ready(page);
  const issued=cli("grants").grants;
  assert.equal(issued.length,before.length+1);
  const grant=issued[0], permit=grant.permit;
  assert.equal(grant.role,"submit");
  assert.equal(grant.project,selected.project);
  assert.equal(permit.plan,selected.id);
  assert.equal(permit.digest,selected.digest);
  assert(Number.isSafeInteger(permit.approval) && permit.approval>0);
  assert(grant.expires<=permit.approved_until);
  const row=page.locator('li:has(button[data-action="revoke"][data-value="'+grant.id+'"])');
  assert.equal(await row.locator('.hash[title="'+selected.id+'"]').count(),1);
  assert.equal(await row.locator('.hash[title="'+selected.digest+'"]').count(),1);
  hidden.push(grant.id);
  const peer=new Peer(grant,true,other);
  await peer.initialize();
  const health=await peer.read("health");
  assert.equal(health.role,"submit");
  assert.deepEqual(health.permit,permit);
  assert.equal(health.expires,grant.expires);
  assert(!("permit" in await existing.read("health")));
  const call={request:request(),plan:selected.id,digest:selected.digest};
  await peer.deny("draft","NOT_SHARED",{request:request(),seeds:[9],rates:[70],epochs:1});
  await peer.deny("approve","NOT_SHARED",call);
  await peer.deny("enqueue","PERMISSION_DENIED",{request:request(),plan:bad.id,digest:bad.digest});
  await peer.deny("enqueue","PERMISSION_DENIED",{...call,digest:bad.digest});
  assert.equal((await peer.read("plans")).items.filter(p=>p.state==="APPROVED").length,2);
  const result=await peer.read("enqueue",call);
  assert.equal(result.tasks.length,1);
  const [task]=result.tasks;
  assert.equal(task.plan,selected.id);
  assert.equal(task.state,"QUEUED");
  assert.deepEqual((await peer.read("enqueue",call)).tasks,result.tasks);
  await peer.deny("enqueue","ALREADY_CONSUMED",{...call,request:request()});
  await existing.deny("enqueue","ALREADY_CONSUMED",{...call,request:request()});
  checkSigned(grant.id,task.id,report,{plan:selected.id,digest:selected.digest});
  assert.equal(cli("diagnostics").diagnostics.active_grants.submit,1);
  await act(page,"revoke",grant.id);
  await confirm(page);
  await peer.deny("enqueue","GRANT_REVOKED",call);
  assert.equal((await peer.rpc("tools/list")).tools.length,0);
  assert.equal(cli("diagnostics").diagnostics.active_grants.submit,0);
  assert.equal((await existing.read("plans")).items.find(p=>p.id===bad.id).state,"APPROVED");
  assert.equal((await existing.read("task",{task:task.id})).task.state,"QUEUED");
  await go(page,"tasks","任务中心");
  await resume(page,existing,[task.id]);
  const completed=await trace(existing,task.id,initial);
  assert.equal(completed.task.attempt,task.attempt);
  assert.equal(cli("health").counts.SUCCEEDED,4);
}
async function runCheck() {
  const code=identity();
  assert.match(code.build,/^[0-9a-f]{64}$/);
  assert.equal(code.edition,wheel?"candidate":"development");
  assert.equal(cli("init").schema,schema);
  opening=true;
  const current=cli("start");
  started=true;
  opening=false;
  assert.equal(current.service,"ONLINE");
  assert.equal(current.build,code.build);
  assert.equal(current.version,code.version);
  if (older.length) assert.equal(current.version,"0.1.0."+older[0].slice(2));
  hidden.push(current.instance,current.controller);
  step("launch browser and issue isolated project grants");
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update"]});
  let page=await paired(current.instance);
  await act(page,"pause");
  await confirm(page);
  const [project,other]=names.map(n=>cli("register","--name",n).project.id);
  const grants=[grant(project,"execute"),grant(project,"execute"),grant(other,"read",expiry?60:600)];
  const left=new Peer(grants[0],true,other);
  const right=new Peer(grants[1],false,other);
  const outsider=new Peer(grants[2],false,project);
  await Promise.all(peers.map(p=>p.initialize()));
  assert.equal(new Set(peers.map(p=>p.child.pid)).size,3);
  const first=await left.read("health");
  assert.equal(first.mode,"PAUSED");
  assert.equal(first.instance_tag,current.instance.slice(0,16));
  assert.equal(first.build,code.build);
  step("review delegated grid, compete for one approval and replay");
  const {winner,remaining,tasks,replay}=await competition(page,[left,right],outsider);
  const ids=tasks.map(task=>task.id);
  const cursor=(await remaining.read("events",{limit:50})).next;
  assert(cursor>0);
  step("retire old tab and restart without consuming again");
  const retired=page;
  page=await paired(current.instance);
  await act(retired,"reload");
  await heading(retired,"需要重新连接");
  await retired.close();
  await page.close();
  assert.equal(cli("stop").service,"STOPPED");
  started=false;
  await winner.deny("health","SERVICE_UNAVAILABLE");
  opening=true;
  const restarted=cli("start");
  started=true;
  opening=false;
  hidden.push(restarted.instance);
  assert.notEqual(restarted.instance,current.instance);
  assert.equal(restarted.controller,current.controller);
  assert.equal(restarted.build,code.build);
  const after=await winner.read("health");
  assert.equal(after.instance_tag,restarted.instance.slice(0,16));
  assert.equal(after.controller_tag,first.controller_tag);
  assert.equal(after.mode,"PAUSED");
  assert.deepEqual((await winner.read("enqueue",replay)).tasks,tasks);
  page=await paired(restarted.instance);
  step("revoke the winning grant, retain the second client and monitor live progress");
  await go(page,"agents","Agent 授权");
  await act(page,"revoke",winner.grant.id);
  await confirm(page);
  assert.equal((await winner.rpc("tools/list")).tools.length,0);
  await winner.deny("enqueue","GRANT_REVOKED",replay);
  const continued=await remaining.read("events",{after:cursor});
  assert(continued.items.some(row=>row.kind==="REVOKED"));
  assert(continued.items.every(row=>row.seq>cursor && row.project===project));
  assert.equal((await remaining.read("plans")).items[0].state,"CONSUMED");
  await resume(page,remaining,ids);
  const comparison=await remaining.read("compare",{tasks:ids});
  assert.deepEqual(comparison.report,cli("compare","--tasks",...ids).report);
  assert.equal(comparison.report.n,2);
  const parent=await trace(remaining,ids[0],initial);
  await go(page,"settings","服务与诊断");
  await act(page,"pause");
  await confirm(page);
  await go(page,"tasks","任务中心");
  step("archive original in GUI, inspect scoped responses and refuse delegated continuation");
  const report=await archive(page,remaining,parent);
  const child=await continuation(page,remaining,parent,report);
  step("verify all transitions, re-pair and reopen unchanged report");
  const count=await history(remaining,[...ids,child]);
  await page.close();
  page=await paired(restarted.instance);
  await go(page,"reports","历史报告");
  await page.locator('[data-report="'+report+'"] a').click();
  await heading(page,"报告详情");
  await ready(page);
  assert.equal(await page.locator('[data-record="'+parent.task.id+'"]').count(),1);
  if (expiry) {
    step("check the independent read client at its actual 60-second expiry");
    const delay=Date.parse(grants[2].expires)-Date.now()+400;
    assert(delay<61000);
    if (delay>0) await pause(delay);
    await outsider.deny("health","GRANT_EXPIRED");
    assert.equal((await outsider.rpc("tools/list")).tools.length,0);
  }
  assert.equal((await remaining.read("tasks")).items.length,3);
  assert.equal(cli("health").counts.SUCCEEDED,3);
  if (!dev9) await boundGrant(page,remaining,other,report);
  assert.equal(browserIssues,0);
  await page.close();
  return {edition:code.edition,version:code.version,build:code.build,browser:browser.version(),
    peers:peers.length,pairs,tasks:dev9?3:4,progress:2*initial+extended+(dev9?0:initial),
    originalEvents:count,expiry,planBound:!dev9};
}

let result,clean=true;
try {
  result=await runCheck();
} catch (error) {
  const frame=String(error.stack||"").match(/check-controller-mixed\.mjs:(\d+):/);
  console.error("Mixed check failed · %s · line %s",stage,frame?.[1]||"unknown");
  process.exitCode=1;
} finally {
  try {await bounded(browser?.close());} catch {clean=false;}
  const closed=await Promise.allSettled(peers.map(p=>p.close()));
  if (closed.some(r=>r.status==="rejected")) clean=false;
  try {
    if (started || opening) {
      if (cli("status").service==="ONLINE") assert.equal(cli("stop").service,"STOPPED");
      assert.equal(cli("status").service,"STOPPED");
    }
    if (clean && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-mixed-")) {
      rmSync(base,{recursive:true,maxRetries:5,retryDelay:150});
    } else clean=false;
  } catch {clean=false;}
  if (!clean) {
    console.error("Mixed check cleanup not confirmed");
    process.exitCode=1;
  }
}
if (!process.exitCode) console.log(JSON.stringify(result));
