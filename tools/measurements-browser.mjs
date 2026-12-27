/** Operator measurement flow, real disposable service and loopback Chromium.
 * node tools/measurements-browser.mjs --source
 * LABMOOR_TEST_PYTHON=/installed/python node tools/measurements-browser.mjs --require-wheel
 * Add --dev11 through --dev15 for schema 8005 through 8007.
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {createHash,randomBytes} from "node:crypto";
import {existsSync,mkdtempSync,readFileSync,realpathSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

const options=process.argv.slice(2);
const source=options.includes("--source");
const older=options.filter(x=>["--dev11","--dev12","--dev13","--dev14","--dev15"].includes(x));
assert(older.length<=1 && source!==options.includes("--require-wheel") && options.length===1+older.length);
const schema=older[0]==="--dev11" || older[0]==="--dev12"?8005:older[0]==="--dev15"?8007:older.length?8006:8008;
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
const base=mkdtempSync(join(tmpdir(),"lm-measurements-"));
const home=join(base,"本机 & 数值");
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,
  TEMP:base,TMP:base,TMPDIR:base,LC_ALL:"C.UTF-8"});
const entry=source?["-c","import sys;sys.path.insert(0,sys.argv.pop(1));"+
  "from labmoor.cli import main;sys.exit(main())",root]:["-m","labmoor"];
const request=()=>randomBytes(16).toString("hex");
const sha=data=>createHash("sha256").update(data).digest("hex");
const desktop={width:1440,height:985},mobile={width:390,height:844};
let started=false,opening=false,browser,page,stage="preflight";
const since=Date.now();
const issues=[],actions=[];
function step(label) {
  stage=label;
  console.log("Measurements · %s at %d ms",stage,Date.now()-since);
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
  if (older.length) assert.equal(service.version,"0.1.0."+older[0].slice(2));
  return service;
}
function stop() {
  assert.equal(cli("stop").service,"STOPPED");
  started=false;
}
function file(name,data) {
  const path=join(base,name);
  writeFileSync(path,data,{flag:"wx"});
  return {path,bytes:Buffer.from(data),sha:sha(data)};
}
const action=name=>page.locator('[data-action="'+name+'"]:visible').first().click();
const find=selector=>page.locator(selector);
const details=id=>cli("series-info","--series",id);
const status=state=>find('.measure-record [data-series-state="'+state+'"]').waitFor();
const count=name=>actions.filter(a=>a.name===name).length;
async function width() {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
    [...document.querySelectorAll("dialog[open] .dialog-body")].every(e=>e.scrollWidth<=e.clientWidth+1)));
}
async function capture(name,focus) {
  await width();
  if (!shots) return;
  if (focus) await find(focus).evaluate(element=>element.scrollIntoView({block:"start"}));
  else await page.evaluate(()=>window.scrollTo(0,0));
  await page.screenshot({path:join(shots,"local-measure-"+name+".png"),animations:"disabled",
    fullPage:!focus && !name.includes("mobile")});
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
      if (/private-filename|[\\/]lm-measurements-/i.test(req.postData())) issues.push("path");
      const size=name==="series-append"?Buffer.from(args.data,"base64").length:null;
      actions.push({name,size,offset:args.offset,revision:args.revision});
    }
    return route.continue();
  });
  await page.goto(pathToFileURL(join(home,launcher)).href,{waitUntil:"commit"});
  await ready();
  assert(!page.url().includes("pair="));
}
async function library() {
  if (await find("#menu-open").isVisible()) await action("menu");
  await find('nav a[href="#measurements"]').click();
  await find("#series-import input[name=label]").waitFor();
  await ready();
  await width();
}
async function view(id) {
  await find('a[href="#measurement/'+id+'"]').first().click();
  await find('.measure-record[data-series="'+id+'"]').waitFor();
  await ready();
}
async function select(data,label) {
  if (label) await find("#series-import input[name=label]").fill(label);
  await find("#series-import input[type=file]").setInputFiles(data.path);
  await ready();
  await find("#series-import button[type=submit]").click();
  await find("dialog[open]").waitFor();
  await width();
}
async function review(data,label) {
  await select(data,label);
  assert.equal(await find("#dialog .measure-sha").textContent(),data.sha);
  assert((await find("#dialog").textContent()).includes(data.bytes.length+" B"));
  assert(!(await find("#dialog").textContent()).includes("private-filename"));
  assert(await find("#dialog-approve").isDisabled());
  assert.equal(await find("#series-import input[type=file]").inputValue(),"");
}
async function accept(ack=false) {
  if (ack) await find("#acknowledge").check();
  await find("#dialog-approve").click();
}
async function close() {
  await find("#dialog-close").click();
  await ready();
}
async function failure(code) {
  await find("dialog[open] code").filter({hasText:code}).waitFor();
  await close();
}
async function download(data) {
  await action("series-download");
  assert.equal(await find("dialog[open] .measure-sha").textContent(),data.sha);
  const completed=page.waitForEvent("download");
  await accept();
  const saved=await completed;
  assert.equal(await saved.failure(),null);
  assert.match(saved.suggestedFilename(),/^labmoor-series-[a-f0-9]{16}\.(csv|jsonl)$/);
  assert(readFileSync(await saved.path()).equals(data.bytes));
  await ready();
}

function csvRows() {
  const rows=["step,segment,split,epoch,samples,loss,accuracy,elapsed_s"];
  for (let i=0;i<2500;i++) {
    const loss=i%9===3?"":(1.0/(1+i/1900)+0.055*Math.cos(i/50)).toFixed(6);
    rows.push([i,0,"train",Math.floor(i/50),i*32,loss,(i/2500).toFixed(4),(i*.3).toFixed(2)].join(","));
  }
  rows.push("0,0,val,0,32,0.4,0.76,0.2","1,0,val,1,64,,0.78,0.5","2,0,val,2,96,0.3,0.79,0.7");
  rows.push("0,1,test,0,32,0.32,0.8,0.3");
  return rows.map(s=>s+"\r\n");
}
async function interrupted(data) {
  step("preview, retention and first verified boundary");
  assert.equal(cli("pause").mode,"PAUSED");
  await library();
  await capture("library");
  const label="验证集复测 01";
  await review(data,label);
  await close();
  assert.equal(count("series-create"),0);
  assert.equal(cli("series-list").items.length,0);
  await review(data,label);
  await find("#series-first").check();
  await capture("consent");
  await accept(true);
  await status("PAUSED");
  await ready();
  const item=cli("series-list").items[0];
  assert.equal(item.sha256,data.sha);
  assert.equal(item.state,"PAUSED");
  assert.equal(item.revision,2);
  assert.equal(item.received,data.bytes.lastIndexOf(10,49151)+1);
  assert(item.received>48128 && item.received<=49152);
  assert.equal(await find("#series-progress progress").getAttribute("value"),String(item.received));
  assert.equal(count("series-create"),1);
  assert.equal(count("series-pause"),1);
  assert.equal(count("series-append"),1);
  await page.reload();
  await status("PAUSED");
  await ready();
  await page.setViewportSize(mobile);
  await capture("paused-mobile");
  await library();
  const budget=cli("series-list").budget;
  assert.equal(budget.reserved,data.bytes.length-item.received);
  assert.equal(budget.used,item.received);
  assert.equal(await find("[data-available]").getAttribute("data-available"),String(budget.available));
  return item;
}
async function resume(data,item) {
  step("same controller restart, re-pair, same-size mismatch and exact resume");
  const before=cli("status");
  await page.close();
  stop();
  const after=start();
  assert.equal(after.controller,before.controller);
  assert.notEqual(after.instance,before.instance);
  assert.equal(after.mode,"PAUSED");
  await pair();
  await library();
  await view(item.id);
  await status("PAUSED");
  const wrong=Buffer.from(data.bytes);
  wrong[wrong.length-4]=48;
  assert(!wrong.equals(data.bytes));
  await select(file("private-filename-other.csv",wrong));
  await failure("FILE_MISMATCH");
  assert.equal(count("series-resume"),0);
  assert.equal(count("series-append"),1);
  assert.deepEqual(details(item.id).series,item);
  await review(data);
  await accept(true);
  await status("QUEUED");
  await ready();
  const writes=actions.filter(a=>a.name==="series-append");
  assert(writes.length>=3);
  assert.equal(writes[1].offset,item.received);
  assert.equal(writes[1].revision,item.revision+1);
  let offset=0;
  for (const part of writes) {
    assert.equal(part.offset,offset);
    offset+=part.size;
    if (offset<data.bytes.length) assert(part.size>48128 && part.size<=49152 && data.bytes[offset-1]===10);
  }
  assert.equal(offset,data.bytes.length);
  assert.equal(count("series-create"),1);
  assert.equal(count("series-resume"),1);
  assert.equal(details(item.id).series.received,data.bytes.length);
  assert.equal(await find(".local-tracking").count(),1);
  await action("follow");
  await ready();
  assert.equal(await find(".local-tracking").count(),0);
  await action("follow");
  await ready();
  assert.equal(await find(".local-tracking").count(),1);
  assert.equal(cli("resume").mode,"RUNNING");
  await status("READY");
  await ready();
  assert.equal(await find(".local-tracking").count(),0);
  assert.equal(await find('[data-action="follow"]').count(),0);
}
async function chart(data,id,lines) {
  step("service curves, sparse groups, keyboard and source bytes");
  const selected=["--series",id];
  const {series,summary}=details(id);
  assert.equal(series.rows,lines.length-1);
  assert.match(series.receipt,/^[a-f0-9]{64}$/);
  const {curve}=cli("series-curve",...selected,"--segment","0","--split","train","--metric","loss");
  assert.equal(curve.method,"minmax");
  assert.equal(curve.n+curve.missing,2500);
  assert(curve.missing>0);
  assert.equal(summary.groups.length,3);
  for (const key of ["n","missing","min","max"]) {
    assert.equal(await find('[data-stat="'+key+'"]').textContent(),String(curve[key]));
  }
  const dots=find(".measure-plot circle");
  assert.equal(await dots.count(),curve.samples.length);
  assert.equal(await find("[data-method]").getAttribute("data-method"),curve.method);
  await capture("chart");
  await dots.last().focus();
  await page.keyboard.press("Home");
  await ready();
  assert.equal(await find("circle:focus").getAttribute("data-series-point"),"0");
  await page.keyboard.press("ArrowRight");
  await ready();
  assert.equal(await find("circle:focus").getAttribute("data-series-point"),"1");
  await page.keyboard.press("Enter");
  const sample=curve.samples[1];
  const raw=lines[sample.line-1];
  await find("dialog[open] .measure-raw").waitFor();
  assert.equal(await find(".measure-raw").textContent(),raw.replace("\r\n","\n"));
  assert((await find("dialog[open]").textContent()).includes("CRLF"));
  assert((await find("dialog[open]").textContent()).includes(sha(raw).slice(0,10)));
  await close();
  await page.keyboard.press("Tab");
  assert.equal(await find("circle:focus").count(),0);
  await find("#series-split").selectOption("val");
  await ready();
  assert.equal(await dots.count(),2);
  assert.equal(await find('[data-stat="missing"]').textContent(),"1");
  assert(!/L/.test(await find(".measure-path").getAttribute("d")));
  await find("#series-metric").selectOption("accuracy");
  await ready();
  assert.equal(await dots.count(),3);
  await dots.first().click();
  await find("dialog[open] .measure-raw").waitFor();
  assert.equal(await find(".measure-raw").textContent(),lines[2501].replace("\r\n","\n"));
  await close();
  await action("next");
  await ready();
  assert.equal(await find("tr[data-file-row]").first().getAttribute("data-file-row"),"13");
  assert.equal(await find("#series-split").inputValue(),"val");
  assert.equal(await find("#series-metric").inputValue(),"accuracy");
  await action("series-row");
  await find("dialog[open] .measure-raw").waitFor();
  assert.equal(await find(".measure-raw").textContent(),lines[13].replace("\r\n","\n"));
  await close();
  await action("previous");
  await ready();
  assert.equal(await find("tr[data-file-row]").first().getAttribute("data-file-row"),"1");
  await find("#series-segment").selectOption("1");
  await ready();
  assert.equal(await find("#series-split").inputValue(),"test");
  assert.equal(await dots.count(),1);
  await find("#series-segment").selectOption("0");
  await ready();
  await find("#series-metric").selectOption("loss");
  await ready();
  await action("theme");
  await page.setViewportSize(mobile);
  await capture("chart-mobile","#series-chart");
  await action("series-point");
  await find("dialog[open] .measure-raw").waitFor();
  await capture("row-mobile");
  await close();
  await download(data);
  const out=join(base,"导出.csv");
  const proof=cli("series-export",...selected,"--out",out);
  assert.equal(proof.sha256,data.sha);
  assert(proof.verified && readFileSync(out).equals(data.bytes));
  await page.setViewportSize(desktop);
  await action("theme");
  await page.setViewportSize(mobile);
}

async function jsonl() {
  step("mobile JSONL without final newline and duplicate rejection");
  const line=JSON.stringify({step:6,split:"test",loss:null,accuracy:.45,f1:.77,uar:.66});
  const data=file("private-filename-样例.jsonl",'{"step":3,"split":"test","accuracy":0.3}\n'+line);
  const label="留出拆分";
  const preview=cli("series-import","--label",label,"--format","jsonl","--file",data.path).preview;
  assert.equal(preview.sha256,data.sha);
  assert.equal(preview.summary.rows,2);
  await library();
  await capture("library-mobile");
  await review(data,label);
  assert.equal(await find("#series-import select").inputValue(),"jsonl");
  await capture("consent-mobile");
  await accept(true);
  await status("READY");
  await ready();
  const item=cli("series-list").items[0];
  assert.equal(item.format,"jsonl");
  assert.deepEqual(details(item.id).summary,preview.summary);
  await action("series-point");
  await find("dialog[open] .measure-raw").waitFor();
  assert.equal(await find(".measure-raw").textContent(),line);
  assert((await find("dialog[open]").textContent()).includes("无换行"));
  await close();
  await download(data);
  await library();
  await review(data,"另一个标签");
  await accept(true);
  await failure("SERIES_EXISTS");
  assert.equal(cli("series-list").items.length,2);
  await page.setViewportSize(desktop);
}
async function rejected(data) {
  step("malformed suffix, unchanged cursor, explicit cancellation and retention");
  const malformed=file("private-filename-order.csv",data.bytes.toString()+"0,1,test,0,32,0.32,0.8,0.3\r\n");
  await review(malformed,"序列冲突");
  await accept(true);
  await failure("SERIES_ORDER");
  await status("RECEIVING");
  const {items:[item],budget}=cli("series-list");
  assert(item.received>=49152 && item.received<item.size);
  assert.equal(budget.reserved,item.size-item.received);
  assert.equal(await find("#series-progress progress").getAttribute("value"),String(item.received));
  assert.equal(await find('[data-action="series-download"]').count(),0);
  await action("series-cancel");
  await close();
  assert.deepEqual(details(item.id).series,item);
  await action("series-cancel");
  await accept();
  await status("CANCELLED");
  await ready();
  const list=cli("series-list");
  assert.equal(list.items[0].state,"CANCELLED");
  assert.equal(list.items[0].received,item.received);
  assert.equal(list.budget.reserved,0);
  assert.equal(list.budget.used,budget.used);
}
async function competing(data) {
  step("CLI preparation, stale review and independent pause");
  const another=file("private-filename-2.csv",data.bytes.toString()+"1,1,test,0,64,0.28,0.82,0.5\r\n");
  const {series:item}=cli("series-import","--file",another.path,"--format","csv","--label","接收冲突",
    "--accept",another.sha,"--request",request(),"--max-parts","1");
  assert.equal(item.state,"RECEIVING");
  await library();
  await view(item.id);
  await review(another);
  const before=count("series-append");
  const paused=cli("series-pause","--series",item.id,"--revision",String(item.revision),"--request",request()).series;
  await accept(true);
  await failure("SERIES_CONFLICT");
  await status("PAUSED");
  assert.equal(count("series-append"),before);
  assert.deepEqual(details(item.id).series,paused);
  await review(another);
  await accept(true);
  await status("READY");
  await ready();
  assert.equal(details(item.id).series.received,another.bytes.length);
}
async function lostReceipt(data) {
  step("real append accepted, browser response interrupted, no replay");
  const another=file("private-filename-3.csv",data.bytes.toString()+"1,1,test,0,64,0.26,0.85,0.6\r\n");
  await library();
  await review(another,"回执中断");
  const before=count("series-append");
  let dropped=0;
  // Forward the real request once, then drop the successful response at this browser.
  const intercept=async route=>{
    if (route.request().postDataJSON().action!=="series-append") return route.fallback();
    const response=await route.fetch();
    if (response.status()!==200) issues.push("unexpected-status");
    dropped++;
    return route.abort("failed");
  };
  await page.route("**/v1/action",intercept);
  await accept(true);
  await find('dialog[open] #dialog-title').filter({hasText:"发送已停止"}).waitFor();
  await page.unroute("**/v1/action",intercept);
  await close();
  await status("RECEIVING");
  assert.equal(dropped,1);
  assert.equal(count("series-append"),before);
  const item=cli("series-list").items[0];
  assert.equal(item.revision,1);
  assert.equal(item.received,another.bytes.lastIndexOf(10,49151)+1);
  assert.equal(await find("#series-progress progress").getAttribute("value"),String(item.received));
  await action("series-pause");
  await status("PAUSED");
  await ready();
  await review(another);
  await accept(true);
  await status("READY");
  await ready();
  assert.equal(details(item.id).series.received,another.bytes.length);
  await download(another);
}
async function interruptAppend(interrupt) {
  // Hold the actual next request in this browser while the operator acts. No synthetic response.
  let release;
  const gate=new Promise(resolve=>{release=resolve;});
  let blocked=false;
  const intercept=async route=>{
    if (!blocked && route.request().postDataJSON().action==="series-append") {
      blocked=true;
      await gate;
    }
    return route.fallback();
  };
  await page.route("**/v1/action",intercept);
  const request=page.waitForRequest(req=>req.url().endsWith("/v1/action") &&
    req.postDataJSON().action==="series-append");
  try {
    await accept(true);
    await request;
    await interrupt();
    assert(blocked);
  } finally {
    release();
  }
  await ready();
  await page.unroute("**/v1/action",intercept);
}
async function leavePage(data) {
  step("manual pause in flight, leave mid-transfer, re-open and explicitly finish");
  const another=file("private-filename-4.csv",data.bytes.toString()+"1,1,test,0,64,0.21,0.88,0.6\r\n");
  await library();
  await review(another,"分段传输");
  await interruptAppend(async()=>{
    await action("series-halt");
    assert(await find('[data-action="series-halt"]').isDisabled());
  });
  await status("PAUSED");
  const item=cli("series-list").items[0];
  assert.equal(item.revision,2);
  assert.equal(item.received,another.bytes.lastIndexOf(10,49151)+1);
  await review(another);
  const writes=count("series-append");
  await interruptAppend(async()=>{
    await find('nav a[href="#measurements"]').click();
    await page.waitForURL("**/#measurements");
    await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
  });
  await find("#series-import input[name=label]").waitFor();
  assert.equal(count("series-append"),writes+1);
  const live=details(item.id).series;
  assert.equal(live.state,"RECEIVING");
  assert.equal(live.received,another.bytes.lastIndexOf(10,item.received+49151)+1);
  assert.equal(live.revision,4);
  await view(item.id);
  assert.equal(await find("#series-import input[type=file]").inputValue(),"");
  assert.equal(await find("#series-progress progress").getAttribute("value"),String(live.received));
  assert.equal(count("series-append"),writes+1);
  await review(another);
  await accept(true);
  await status("READY");
  await ready();
  assert.equal(count("series-append"),writes+2);
  assert.equal(details(item.id).series.received,another.bytes.length);
}
async function test() {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  await pair();
  const lines=csvRows();
  const csv=file("private-filename-资料 & 表.csv",lines.join(""));
  const item=await interrupted(csv);
  await resume(csv,item);
  await chart(csv,item.id,lines);
  await jsonl();
  await rejected(csv);
  await competing(csv);
  await lostReceipt(csv);
  await leavePage(csv);
  step("verify operator-only workflow remains separate from experiments");
  assert.equal(cli("tasks").items.length,0);
  assert.equal(cli("projects").projects.length,0);
  assert.equal(cli("series-list").items.length,6);
  assert.deepEqual(issues,[]);
  await page.close();
  stop();
  console.log("Verified two pairings, 390px + desktop, six files, source rows, raw bytes, restart, refusal and reconciliation.");
}

try {
  await test();
} catch (error) {
  // Do not log selected file bytes, private paths, request contents or session data.
  console.error("Measurements browser failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/measurements-browser\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-measurements-")) {
    rmSync(base,{recursive:true});
  }
}
