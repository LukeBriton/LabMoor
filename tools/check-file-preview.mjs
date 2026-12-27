/** Actual local service and isolated Chromium, synthetic data only.
 * LABMOOR_TEST_PYTHON=/absolute/python node tools/check-file-preview.mjs --source
 * Or use --require-wheel with an installed candidate. LABMOOR_TEST_SHOTS is optional.
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {existsSync,lstatSync,mkdirSync,mkdtempSync,readFileSync,realpathSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

import {browserOptions} from "./controller-releases.mjs";
const {source,schema}=browserOptions(24);
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
if (shots) assert(isAbsolute(shots) && !/^[/\\]{2}/.test(shots) && lstatSync(shots).isDirectory());
assert(!process.env.DEBUG && !process.env.PWDEBUG);
const base=mkdtempSync(join(tmpdir(),"lm-preview-"));
const home=join(base,"本机 & 数值");
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,
  TEMP:base,TMP:base,TMPDIR:base,LC_ALL:"C.UTF-8"});
const entry=source?["-c","import sys;sys.path.insert(0,sys.argv.pop(1));"+
  "from labmoor.cli import main;sys.exit(main())",root]:["-m","labmoor"];

const sha=data=>createHash("sha256").update(data).digest("hex");
const desktop={width:1440,height:985},mobile={width:390,height:844};
let started=false,opening=false,browser,page,stage="preflight";
const since=Date.now();
const issues=[],actions=[];
function step(label) {
  stage=label;
  console.log("File preview · %s at %d ms",stage,Date.now()-since);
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

const main="#shell:not([aria-busy])";
const form="#preview-form";
const accept="#dialog[open] #dialog-approve";
const budget=()=>cli("series-list").budget;
let intercept=null,downloads=0;

async function fits() {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
    [...document.querySelectorAll("#dialog[open] .dialog-body, .preview-grid, .preview-hash, #preview-result")]
      .every(e=>e.scrollWidth<=e.clientWidth+1)));
}

async function capture(name,focus="") {
  await fits();
  if (!shots) return;
  await find("#notice.show").waitFor({state:"hidden"});
  if (focus) await find(focus).evaluate(e=>e.scrollIntoView({block:"start"}));
  else await page.evaluate(()=>scrollTo(0,0));
  assert(!/(#pair=|bearer |file:|127\.0\.0\.1|private-filename)/i.test(await find("body").innerText()));
  const png=await page.screenshot({animations:"disabled",mask:[find(".nav-foot .local small:last-child")],
    maskColor:"#152f3a",fullPage:!focus && !name.includes("mobile")});
  writeFileSync(join(shots,"preview-"+name+".png"),png,{flag:"wx",mode:0o600});
}

async function ready() {
  await find(main+" .local-workspace").waitFor();
  assert.equal(await find("#local-warning:not(:empty)").count(),0);
  assert.deepEqual(issues,[]);
}

async function pair() {
  const {launcher}=cli("open","--no-browser");
  assert.match(launcher,/^research\/sessions\/open-[a-f0-9]{16}\.html$/);
  page=await browser.newPage({viewport:desktop,locale:"zh-CN",serviceWorkers:"block"});
  page.setDefaultTimeout(20000);
  page.on("pageerror",()=>issues.push("page"));
  page.on("dialog",async d=>{issues.push("dialog");await d.dismiss();});
  page.on("download",()=>downloads++);
  const launch=pathToFileURL(join(home,launcher)).href;
  let origin="";
  await page.context().route("**/*",async route=>{
    try {
      const req=route.request(),url=new URL(req.url());
      if (url.protocol==="file:") {
        assert(url.href===launch && req.method()==="GET");
        return route.continue();
      }
      if (url.protocol==="blob:") {
        assert(url.origin===origin);
        return route.continue();
      }
      assert(url.protocol==="http:" && url.hostname==="127.0.0.1" && !url.search && !url.username && !url.password);
      origin ||= url.origin;
      assert.equal(url.origin,origin);
      if (req.method()==="POST") assert(["/v1/action","/v1/session","/v1/pair"].includes(url.pathname));
      if (url.pathname==="/v1/action") {
        const {action:name,args}=req.postDataJSON();
        assert(!/private-filename|lm-preview-|未发标签|opaque-private/i.test(req.postData()));
        assert(["health","projects","tasks","plans","series-list","series-info","series-create","series-append",
          "series-pause","series-resume","series-curve","series-data","file-preview-start","file-preview-append",
          "file-preview-drop","file-preview-read"].includes(name));
        const size=args.data?Buffer.from(args.data,"base64").length:0;
        assert(size<=49152);
        if (name==="file-preview-start") assert.deepEqual(Object.keys(args).sort(),
          ["kind","mappings","omit_zero_lr","restart_at","sha256","size"]);
        if (name==="file-preview-append") assert.deepEqual(Object.keys(args).sort(),["data","id","offset"]);
        if (name==="file-preview-read") assert.deepEqual(Object.keys(args).sort(),["digest","id","offset","part"]);
        actions.push({name,offset:args.offset,size,part:args.part});
        if (intercept && await intercept(route,name,args)) return;
      }
      await route.continue();
    } catch {
      issues.push("route");
      await route.abort().catch(()=>{});
    }
  });
  await page.goto(launch,{waitUntil:"commit"});
  await ready();
  assert(page.url()===origin+"/");
}

async function library() {
  if (await find("#menu-open").isVisible()) await action("menu");
  await find('nav a[href="#measurements"]').click();
  await find(main+" #series-import").waitFor();
  await ready();
}

async function enter() {
  await find('main a[href="#filepreview"]').click();
  await find(main+" "+form).waitFor();
  await ready();
  assert.equal(await find("#preview-kind").inputValue(),"csv");
  await fits();
}

async function select(data,kind,options={}) {
  const before=count("file-preview-start");
  await find("#preview-kind").selectOption(kind);
  await find("#preview-source").setInputFiles(data.path);
  if (kind==="trainer" || kind==="lightning") {
    await find(form+" [name=starts]").fill(options.starts || "");
    await find(form+" [name=omit]").setChecked(!!options.omit);
  }
  if (kind==="lightning") await find(form+" [name=mappings]").fill((options.mapping || []).join("\n"));
  assert.equal(count("file-preview-start"),before);
  assert.equal(await find("#preview-result > *").count(),0);
}

async function confirm(data,cancel=false) {
  const before=count("file-preview-start");
  await find(form+" button[type=submit]").press("Enter");
  await find(accept).waitFor();
  assert.equal(count("file-preview-start"),before);
  assert.equal(await find("#dialog[open] .measure-sha").innerText(),data.sha);
  assert(await find(accept).isDisabled());
  await fits();
  if (cancel) {
    await page.keyboard.press("Escape");
    await ready();
    assert.equal(count("file-preview-start"),before);
  } else {
    await find("#dialog[open] #acknowledge").check();
    await find(accept).click();
  }
}

async function completed(data,expected) {
  await find(main+" #preview-import").waitFor();
  await ready();
  await fits();
  const values=await find("#preview-result .preview-hash code").allTextContents();
  assert.equal(values[0],data.sha);
  assert.match(values[1],/^[0-9a-f]{64}$/);
  if (expected) {
    assert.deepEqual(values,[data.sha,expected.digest,expected.output.sha256,expected.provenance.sha256]);
    assert.equal(await find(".preview-coverage li").count(),expected.groups.length);
  } else assert.equal(values.length,2);
  assert(!/opaque-private|private-filename/i.test(await find("#preview-result").innerText()));
  assert(await find("#preview-result").evaluate(e=>document.activeElement===e));
}

async function failure(code) {
  await find(main+' #preview-result [role="alert"]').waitFor();
  assert((await find("#preview-result").innerText()).includes(code));
  assert.equal(await find("#preview-import,#preview-result [data-action=preview-output]").count(),0);
  await ready();
  await fits();
}

async function acceptImport(label,expected,{pause=false,cancel=false}={}) {
  const writes=count("series-create");
  await find("#preview-import [name=label]").fill(label);
  await find("#preview-import button").click();
  await find(accept).waitFor();
  assert.equal(await find("#dialog[open] .measure-sha").innerText(),expected);
  assert(await find(accept).isDisabled());
  assert.equal(count("series-create"),writes);
  await fits();
  if (cancel) {
    await page.keyboard.press("Escape");
    await ready();
    assert.equal(count("series-create"),writes);
    return;
  }
  if (pause) await find("#series-first").check();
  await find("#dialog[open] #acknowledge").check();
  await find(accept).click();
}

function conversion(kind,data,options={}) {
  const args=[...entry,"controller",kind+"-convert","--file",data.path];
  if (options.starts) for (const n of options.starts.split(",")) args.push("--restart-at",n);
  if (options.omit) args.push("--omit-zero-lr");
  for (const value of options.mapping || []) args.push("--map",value);
  return {args,preview:run([...args,"--json"]).preview};
}

async function both(kind,reference) {
  const {args,preview}=reference;
  const target=join(base,kind+" 核对");
  mkdirSync(target,{mode:0o700});
  for (const part of ["output","provenance"]) {
    const promised=page.waitForEvent("download");
    await action("preview-"+part);
    const saved=await promised;
    const expected=preview[part];
    assert.equal(saved.suggestedFilename(),expected.file);
    const content=readFileSync(await saved.path());
    assert.equal(content.length,expected.size);
    assert.equal(sha(content),expected.sha256);
    writeFileSync(join(target,expected.file),content,{flag:"wx",mode:0o600});
    await ready();
  }
  assert.equal(run([...args,"--verify",target,"--accept",preview.digest,"--json"]).verified,true);
  return join(target,preview.output.file);
}

async function standardFiles(initial) {
  step("standard CSV, consent and invalid order");
  await library();
  await capture("entry");
  await enter();
  const invalid=file("private-filename-invalid.csv","step,split,loss\n1,train,1\n1,train,2\n");
  await select(invalid,"csv");
  await confirm(invalid,true);
  await confirm(invalid);
  await failure("SERIES_ORDER");
  assert.deepEqual(budget(),initial);
  const csv=file("private-filename-标准.csv","step,split,loss\r\n0,train,1.0\r\n0,val,2e-4");
  await select(csv,"csv");
  await confirm(csv);
  await completed(csv);
  await acceptImport("未发标签",csv.sha,{cancel:true});
  assert.deepEqual(budget(),initial);
  await find("#preview-kind").selectOption("jsonl");
  assert.equal(await find("#preview-import").count(),0);
  const json=file("private-filename-记录.jsonl",'{"step":1,"split":"val","f1":0.72}');
  await select(json,"jsonl");
  await confirm(json);
  await completed(json);
  await action("preview-close");
  await ready();
  assert.deepEqual(budget(),initial);
  return csv;
}

async function trainer(initial) {
  step("Trainer, omission, explicit restart, two CLI-verified outputs and refusal");
  const data=file("训练历史.json",'{"private":"opaque-private","log_history":['+
    '{"step":1,"epoch":0.5,"loss":1.0,"eval_accuracy":0.7,"learning_rate":0},'+
    '{"step":0,"epoch":0,"loss":1e-3,"eval_f1":1.0}]}');
  const options={starts:"2",omit:true};
  const reference=conversion("trainer",data,options);
  await select(data,"trainer",{starts:"2"});
  await confirm(data);
  await failure("SERIES_NUMBER");
  await select(data,"trainer",options);
  await confirm(data);
  await completed(data,reference.preview);
  await both("trainer",reference);
  const label=find("#preview-import [name=label]");
  await label.fill("未发标签");
  intercept=async(route,name)=>{
    if (name==="file-preview-read") {
      intercept=null;
      await label.fill("已修改标签");
    }
    return false;
  };
  await find("#preview-import button").click();
  await ready();
  assert.equal(await label.inputValue(),"已修改标签");
  assert.equal(await find("#dialog[open]").count(),0);
  await acceptImport("未发标签",reference.preview.output.sha256,{cancel:true});
  await find(form+" [name=omit]").uncheck();
  assert.equal(await find("#preview-import").count(),0);
  assert.equal(count("series-create"),0);
  assert.deepEqual(budget(),initial);
}

function wideFile() {
  const lines=["step,epoch,custom_train,custom_val,extra,another,rate,memo",
    '0,0,1.0,,,,1e-3,"opaque-private,note"',
    "0,0,,0.40,,,,",
    "0,0,,4e-1,,0.8,,",
    "0,0,,,,,,ignored"];
  for (let i=0;i<1300;i++) {
    lines.push([i,0,"0.25","","","","0","opaque-private"].join(","));
    lines.push([i,0,"","0.4","","0.8","",""].join(","));
  }
  return file("稀疏日志 & 复验.csv",lines.join("\r\n"));
}

async function lightning(initial) {
  step("sparse Lightning, conflicts, mappings and bounded reads");
  await page.setViewportSize(mobile);
  const conflict=file("private-filename-冲突.csv","step,val_loss\n0,1.0\n0,1.1\n");
  await select(conflict,"lightning");
  await confirm(conflict);
  await failure("LIGHTNING_CONFLICT");
  assert.deepEqual(budget(),initial);
  const data=wideFile();
  const options={starts:"6",omit:true,mapping:["3:train:loss","4:val:loss","6:val:f1","7:train:lr"]};
  const reference=conversion("lightning",data,options);
  const {preview}=reference;
  assert.deepEqual([preview.merged,preview.duplicates,preview.ignored.zero_lr],[1,1,1300]);
  await select(data,"lightning",options);
  await capture("lightning-mobile");
  await confirm(data);
  await completed(data,preview);
  assert.match(await find("#preview-result").innerText(),/等值重复 1 项/);
  assert.match(await find("#preview-result").innerText(),/已省略 1300 项/);
  await capture("groups-mobile","#preview-progress");
  await page.setViewportSize(desktop);
  await find('.toolbar [data-action="theme"]').click();
  await capture("receipt-dark","#preview-progress");
  const rows=await both("lightning",reference);
  assert.deepEqual(budget(),initial);
  assert.equal(count("series-create"),0);
  step("independent JSONL intake, pause and exact resume");
  await page.setViewportSize(mobile);
  await acceptImport("自定义列 复验",preview.output.sha256,{pause:true});
  await status("PAUSED");
  await ready();
  const record=cli("series-list").items[0];
  assert.equal(record.sha256,preview.output.sha256);
  assert.equal(record.format,"jsonl");
  assert.equal(record.size,preview.output.size);
  assert(record.received>0 && record.received<record.size);
  assert.equal(budget().reserved,record.size-record.received);
  await find("#series-import input[type=file]").setInputFiles(rows);
  await find("#series-import button").click();
  await find("#dialog[open] #acknowledge").check();
  await find(accept).click();
  await status("READY");
  await ready();
  const stored=details(record.id).series;
  assert.equal(stored.sha256,preview.output.sha256);
  assert.equal(stored.rows,preview.output.rows);
  assert.equal(budget().used,preview.output.size);
  assert.equal(budget().reserved,0);
  assert.equal(count("series-create"),1);
  await page.setViewportSize(desktop);
  await library();
  await enter();
}

async function interrupted() {
  step("tampered reads and mid-upload navigation");
  const room=budget();
  const data=file("private-filename-默认.csv","step,train_loss,val_loss,val_acc\n0,1.0,,\n0,,0.4,\n0,,,0.7");
  const expected=conversion("lightning",data).preview;
  for (const change of ["hash","length"]) {
    await select(data,"lightning");
    await confirm(data);
    await completed(data,expected);
    const before=downloads;
    intercept=async(route,name)=>{
      if (name!=="file-preview-read") return false;
      intercept=null;
      const response=await route.fetch({maxRedirects:0,maxRetries:0});
      const body=await response.json();
      const bytes=Buffer.from(body.result.data,"base64");
      bytes[0]^=1;
      body.result.data=(change==="length"?bytes.subarray(1):bytes).toString("base64");
      await route.fulfill({response,json:body});
      return true;
    };
    await action(change==="hash"?"preview-output":"preview-provenance");
    await failure("PREVIEW_CHANGED");
    assert.equal(downloads,before);
    assert.deepEqual(budget(),room);
  }
  const big=file("private-filename-分页.csv","step,train_loss,memo\n"+
    Array.from({length:3500},(_,i)=>i+",1.0,"+"x".repeat(48)).join("\n"));
  await select(big,"lightning");
  const before=count("file-preview-append");
  let resume,notify;
  const release=new Promise(resolve=>{resume=resolve;});
  const pending=new Promise(resolve=>{notify=resolve;});
  intercept=async(route,name)=>{
    if (name!=="file-preview-append") return false;
    intercept=null;
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    notify();
    await release;
    await route.fulfill({response});
    return true;
  };
  await confirm(big);
  let watchdog;
  try {
    await Promise.race([pending,new Promise((_,reject)=>{watchdog=setTimeout(()=>reject(new Error("timeout")),12000);})]);
    await find("main a[href='#measurements']").first().click();
    await page.waitForURL("**/#measurements");
  } finally {
    clearTimeout(watchdog);
    resume();
  }
  await find(main+" #series-import").waitFor();
  assert.equal(count("file-preview-append"),before+1);
  assert.deepEqual(budget(),room);
  await enter();
}

async function lostCreate(csv) {
  step("lost durable create response, no second submission");
  await select(csv,"csv");
  await confirm(csv);
  await completed(csv);
  const created=count("series-create"),appended=count("series-append");
  intercept=async(route,name)=>{
    if (name!=="series-create") return false;
    intercept=null;
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    assert(response.ok());
    await response.dispose();
    await route.abort();
    return true;
  };
  await acceptImport("独立核对",csv.sha);
  await find("#dialog[open]").getByText(/未自动重试/).waitFor();
  await find("#dialog-close").click();
  await ready();
  assert.equal(count("series-create"),created+1);
  assert.equal(count("series-append"),appended);
  const item=cli("series-list").items[0];
  assert.equal(item.sha256,csv.sha);
  assert.equal(item.received,0);
  assert.equal(await find('#series-import').count(),1);
  await find('a[href="#measurement/'+item.id+'"]').first().click();
  await status("RECEIVING");
  await ready();
  await find("#series-import input[type=file]").setInputFiles(csv.path);
  await find("#series-import button").click();
  await find("#dialog[open] #acknowledge").check();
  await find(accept).click();
  await status("READY");
  assert.equal(count("series-create"),created+1);
}

async function deadline(csv) {
  step("simulated client deadline, stale confirmation disabled");
  const room=budget();
  await library();
  await enter();
  await page.clock.install();
  await select(csv,"csv");
  await confirm(csv);
  await completed(csv);
  await find("#preview-import [name=label]").fill("未发标签");
  await find("#preview-import button").click();
  await find(accept).waitFor();
  await page.clock.fastForward(181000);
  await failure("PREVIEW_CLOSED");
  assert.equal(await find("#dialog[open], #preview-import").count(),0);
  assert.deepEqual(budget(),room);
}

async function featureChecks(csv) {
  step("simulated health without the feature and while draining");
  const room=budget();
  for (const state of ["unsupported","draining"]) {
    intercept=async(route,name)=>{
      if (name!=="health") return false;
      intercept=null;
      const response=await route.fetch({maxRedirects:0,maxRetries:0});
      const body=await response.json();
      if (state==="unsupported") body.result.features=body.result.features.filter(v=>v!=="metrics-preview-1");
      else body.result.mode="DRAINING";
      await route.fulfill({response,json:body});
      return true;
    };
    await page.reload();
    await ready();
    if (state==="unsupported") {
      assert.equal(await find(form+", main a[href='#filepreview']").count(),0);
      assert.equal(await find("#series-import").count(),1);
    } else {
      await select(csv,"csv");
      await confirm(csv);
      await completed(csv);
      assert(await find("#preview-import button").isDisabled());
      await action("preview-close");
      await ready();
    }
  }
  assert.deepEqual(budget(),room);
}

async function test() {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  browser=await chromium.launch({headless:true,chromiumSandbox:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update","--disable-sync","--no-proxy-server",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]});
  console.log("Chromium %s",browser.version());
  await pair();

  const initial=budget();
  assert.equal(initial.count,0);
  const csv=await standardFiles(initial);
  await trainer(initial);
  await lightning(initial);
  await interrupted();
  await featureChecks(csv);
  await page.reload();
  await ready();
  await lostCreate(csv);
  await deadline(csv);
  assert.equal(cli("tasks").items.length,0);
  assert.equal(cli("projects").projects.length,0);
  assert.equal(cli("series-list").items.length,2);
  assert.deepEqual(issues,[]);
  await page.close();
  stop();
  console.log("Verified four file kinds, no preview reservations, four CLI-verified downloads, independent approval and exact resume.");
}

try {
  await test();
} catch (error) {
  // Do not log selected file bytes, private paths, request contents or session data.
  console.error("File preview browser failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-file-preview\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-preview-")) {
    rmSync(base,{recursive:true});
  }
}
