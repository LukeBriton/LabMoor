/** Compare synthetic measurement groups against a disposable controller and real Chromium.
 * node tools/check-cohort.mjs --source
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-cohort.mjs --require-wheel
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {createHash,randomBytes} from "node:crypto";
import {existsSync,mkdtempSync,readFileSync,realpathSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

import {browserOptions} from "./controller-releases.mjs";
const {source,schema}=browserOptions(20);
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
const base=mkdtempSync(join(tmpdir(),"lm-cohort-"));
const home=join(base,"交叉验证 & 种子");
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
  console.log("Cohort · %s at %d ms",stage,Date.now()-since);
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

function upload(index) {
  const segment=index===0?1:0;
  const rows=[{segment:0,split:"train",step:index,loss:2+index}];
  if (index!==6) {
    const accuracy=[1,.5,.25,.125,1,.75,.8,null,.5,.875,.875][index] ?? null;
    rows.push({segment,split:"val",step:index===3?41:42,loss:1,accuracy});
  }
  rows.push({segment,split:"test",step:42,loss:index===0?1e-8:index+.5});
  const format=index%2?"jsonl":"csv";
  const keys=["segment","split","step","loss","accuracy"];
  const lines=format==="csv"?[keys.join(","),...rows.map(r=>keys.map(k=>r[k] ?? "").join(","))]:
    rows.map(r=>JSON.stringify(r));
  const content=Buffer.from(lines.join(format==="csv"?"\r\n":"\n"),"utf8");
  const label="测试资料 "+index;
  const path=join(base,label+"."+format);
  writeFileSync(path,content,{flag:"wx",mode:0o600});
  const hash=createHash("sha256").update(content).digest("hex");
  const {series}=cli("series-import","--format",format,"--file",path,"--label",label,
    "--accept",hash,"--request",randomBytes(16).toString("hex"));
  assert.equal(series.sha256,hash);
  return series.id;
}

async function prepare() {
  step("CLI imports and two catalogue pages");
  const ids=Array.from({length:21},(_,i)=>upload(i));
  const deadline=Date.now()+45000;
  while (true) {
    const items=cli("series-list","--limit","50").items;
    assert.equal(items.length,21);
    if (items.every(item=>item.state==="READY")) break;
    assert(Date.now()<deadline);
    await new Promise(resolve=>setTimeout(resolve,160));
  }
  assert.equal(cli("pause").mode,"PAUSED");
  const pending=upload(21);
  assert.equal(cli("series-list","--limit","1").items[0].state,"QUEUED");
  return {ids,pending};
}

const find=selector=>page.locator(selector);
const input=name=>find('#cohort-design [name="'+name+'"]');
const click=(name,value="")=>find('[data-action="cohort-'+name+'"][data-value="'+value+'"]').first().click();
const requests=()=>actions.filter(a=>a.action==="series-cohort").map(a=>a.args);
const ready=async(selector=".local-workspace")=>{
  await find("#shell:not([aria-busy]) "+selector).first().waitFor();
  assert.equal(await find("#local-warning:not(:empty)").count(),0);
  assert.deepEqual(issues,[]);
};

async function pair() {
  const {launcher}=cli("open","--no-browser");
  assert.match(launcher,/^research\/sessions\/open-[a-f0-9]{16}\.html$/);
  const uri=pathToFileURL(join(home,launcher)).href;
  page=await browser.newPage({viewport:desktop,locale:"zh-CN",acceptDownloads:true});
  page.setDefaultTimeout(16000);
  page.on("pageerror",()=>issues.push("page"));
  page.on("dialog",async d=>{ issues.push("dialog");await d.dismiss(); });
  await page.context().route("**/*",async route=>{
    const req=route.request();
    const {protocol,hostname,pathname}=new URL(req.url());
    if (req.url()===uri || protocol==="blob:") return route.continue();
    if (protocol!=="http:" || hostname!=="127.0.0.1") {
      issues.push("off-loopback");
      return route.abort();
    }
    if (pathname==="/v1/action") {
      const {action,args}=req.postDataJSON();
      if (!["health","projects","tasks","plans","series-list","series-info","series-cohort"].includes(action)) {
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

async function capture(name,selector) {
  const area=find(selector);
  await area.evaluate(el=>el.scrollIntoView({block:"start"}));
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
    [...document.querySelectorAll(".cohort,.cohort-group,.cohort-member,.cohort section,.cohort article")]
      .every(e=>e.scrollWidth<=e.clientWidth+1)));
  if (page.viewportSize().width===mobile.width) {
    assert(await page.evaluate(()=>[...document.querySelectorAll(".cohort .table-wrap")]
      .every(e=>e.scrollWidth<=e.clientWidth+1)));
  }
  if (shots) await page.screenshot({path:join(shots,"cohort-"+name+".png"),animations:"disabled"});
}

async function downloaded(name,action) {
  const count=actions.length;
  const [download]=await Promise.all([page.waitForEvent("download"),click(action)]);
  assert.equal(download.suggestedFilename(),"labmoor-cohort-"+action+".json");
  const path=join(base,name+"-"+action+".json");
  await download.saveAs(path);
  assert.equal(actions.length,count);
  return {path,body:JSON.parse(readFileSync(path,"utf8"))};
}

function verify(path,designPath,verdict) {
  const checked=run(["-c",`
import json,sys
from pathlib import Path
if sys.argv[1]: sys.path.insert(0,sys.argv[1])
from labmoor.private import digest,encode
raw=Path(sys.argv[2]).read_bytes()
packet=json.loads(raw)
assert set(packet)=={"preview","result"} and encode(packet)==raw
preview,result=packet["preview"],packet["result"]
assert preview["design"]==json.loads(Path(sys.argv[3]).read_bytes())
assert preview["digest"]==digest({k:v for k,v in preview.items() if k!="digest"})
assert result["verdict"]==sys.argv[4]
assert result.pop("evidence")==digest(packet)
if sys.argv[4]=="RANKED":
    assert result["cells"][0]["value"]==1.0 and type(result["cells"][0]["value"]) is float
if sys.argv[4]=="DESCRIPTIVE":
    assert result["cells"][0]["value"]==1e-8
print(json.dumps({"ok":True}))
`,source?root:"",path,designPath,verdict]);
  assert.equal(checked.ok,true);
}

async function assign(group,index,id,unit) {
  if (index) await click("add",String(group));
  const key=group+"-"+index;
  await input("file-"+key).selectOption(id);
  await input("unit-"+key).fill(String(unit));
}

async function setup({ids,pending}) {
  step("navigate, query segments, and set assignments by keyboard");
  await find('nav a[href="#measurements"]').click();
  await ready("#series-import");
  const before=actions.length;
  await find('a[href="#cohort"]').press("Enter");
  await ready("#cohort-design");
  assert.equal(actions.slice(before).filter(c=>c.action==="series-list").length,2);
  assert.equal(await input("file-0-0").locator("option").count(),22);
  assert.equal(await find('#cohort-design option[value="'+pending+'"]').count(),0);
  await input("step").fill("42");
  await input("label-0").fill("原方案");
  await input("label-1").fill("调整方案");
  await assign(0,0,ids[0],0);
  await click("segments","0-0");
  await ready("#cohort-hint-0-0 details");
  assert.match(await find("#cohort-hint-0-0").innerText(),/验证集.*42/);
  await click("pick","0-0-1");
  assert.equal(await input("segment-0-0").inputValue(),"1");
  await assign(1,0,ids[0],0);
  await find('#cohort-design [type="submit"]').click();
  await ready("#cohort-warning .note");
  assert.match(await find("#cohort-warning").innerText(),/尚未分配/);
  await input("file-1-0").selectOption(ids[4]);
  await assign(0,1,ids[1],0);
  await find('#cohort-design [type="submit"]').click();
  assert.match(await find("#cohort-warning").innerText(),/不能重复编号/);
  assert.equal(requests().length,0);
  await input("unit-0-1").fill("7");
  await assign(1,1,ids[5],7);
  await capture("editor","#cohort-design");
  await page.setViewportSize(mobile);
  await capture("editor-390","#cohort-design");
  await page.setViewportSize(desktop);
  await assign(0,2,ids[2],9);
  await assign(0,3,ids[3],10);
  await assign(1,2,ids[6],9);
  await assign(1,3,ids[7],10);
  await assign(1,4,ids[8],11);
  await click("group");
  await input("label-2").fill("另一组");
  await assign(2,0,ids[9],0);
  await assign(2,1,ids[10],7);
  await click("group");
  await click("remove","3");
  await click("add","2");
  await click("drop","2-2");
  assert.equal(await find(".cohort-group").count(),3);
  assert.equal(await find(".cohort-member").count(),11);
  await click("reset");
  await find("#dialog-close").click();
  await ready("#cohort-design");
  assert.equal(await find(".cohort-member").count(),11);
  await click("remove","2");
  await find("#dialog-close").click();
  await ready("#cohort-design");
  assert.equal(await find(".cohort-group").count(),3);
}

async function review() {
  const count=requests().length;
  await find('#cohort-design [type="submit"]').click();
  await ready("#cohort-review");
  assert.equal(requests().length,count+1);
  assert.deepEqual(Object.keys(requests().at(-1)),["design"]);
  assert(await find("#cohort-confirm").isDisabled());
  assert.equal(await find("#cohort-review article").count(),11);
  assert.equal(await find("#cohort-review article code").count(),33);
  assert.equal(await find("#cohort-result").count(),0);
  assert.equal(await find('[data-action="cohort-evidence"]').count(),0);
  assert.equal(await page.evaluate(()=>document.activeElement.id),"cohort-review");
  return find("#cohort-review .cohort-digest").innerText();
}

async function compare(name,verdict) {
  const reviewed=await review();
  if (name==="val") await capture("review","#cohort-review");
  const design=await downloaded(name,"design");
  assert.deepEqual(design.body,requests().at(-1).design);
  await find("#cohort-consent").check();
  assert(await find("#cohort-confirm").isEnabled());
  await find("#cohort-confirm").press("Enter");
  await ready("#cohort-result");
  assert.deepEqual(requests().at(-1),{design:design.body,reviewed});
  assert.equal(await page.evaluate(()=>document.activeElement.id),"cohort-result");
  const packet=await downloaded(name,"evidence");
  verify(packet.path,design.path,verdict);
  const {result,preview}=packet.body;
  assert.equal(preview.digest,reviewed);
  assert.equal(await find("#cohort-result > .cohort-digest").innerText(),result.evidence);
  assert.equal(await find(".cohort-matrix tbody tr").count(),5);
  assert.equal(await find(".cohort-matrix tbody td").count(),15);
  await capture(name,"#cohort-result");
  return result;
}

async function exercise() {
  step("reviewed validation ranking, missing cells, and exact download");
  const ranked=await compare("val","RANKED");
  assert.deepEqual(ranked.common,[0,7]);
  assert.deepEqual(ranked.excluded,[9,10,11]);
  assert.deepEqual(ranked.groups.map(g=>g.rank),[3,1,1]);
  const matrix=await find(".cohort-matrix").innerText();
  for (const phrase of ["未分配文件","无此拆分或片段","无此步号","该行无此指标","偏移","长度"])
    assert(matrix.includes(phrase));
  await find('[data-action="theme"]:visible').first().click();
  await page.setViewportSize(mobile);
  await capture("ranking-390","#cohort-result");
  await capture("matrix-390",".cohort-matrix");
  await find("#cohort-result details summary").press("Enter");
  await capture("sources-390","#cohort-result .cohort-sources");
  step("fold comparison, test-set descriptive statistics, and insufficient common data");
  await input("axis").selectOption("fold");
  assert.equal(await find("#cohort-result").count(),0);
  assert.equal(await find('[data-cohort-unit]').first().textContent(),"折号");
  await input("split").selectOption("test");
  await input("metric").selectOption("loss");
  const test=await compare("test","DESCRIPTIVE");
  assert.equal(test.direction,"minimize");
  assert(test.groups.every(g=>g.rank===null));
  assert.doesNotMatch(await find(".cohort-table").first().innerText(),/名次/);
  assert.match(await find("#cohort-result").innerText(),/测试集只做描述/);
  await input("step").fill(String(Number.MAX_SAFE_INTEGER));
  const sparse=await compare("insufficient","INSUFFICIENT");
  assert.deepEqual(sparse.common,[]);
  assert(sparse.groups.every(g=>g.mean===null && g.stdev===null));
  assert.match(await find("#cohort-result").innerText(),/至少需要 2/);
  await page.setViewportSize(desktop);
}

const designFile=()=>join(base,"val-design.json");
const picker=()=>find("#cohort-file");
const assignments=()=>find("#cohort-design").evaluate(form=>Array.from(new FormData(form)));
const localFile=buffer=>({name:"local-only-plan.json",mimeType:"application/json",buffer});
const localPlan=data=>localFile(Buffer.from(JSON.stringify(data,null,2)+"\n","utf8"));

async function choosePlan() {
  const [chooser]=await Promise.all([page.waitForEvent("filechooser"),click("load")]);
  await chooser.setFiles(designFile());
  await ready("#cohort-match .cohort-matches");
}

async function reloadPlan({ids,pending}) {
  step("local design reload from the actual download, cancellation, and absent sources");
  const before=actions.length;
  const original=await assignments();
  const bytes=readFileSync(designFile());
  const plan=JSON.parse(bytes.toString("utf8"));
  assert.equal(plan.groups[0].members[0].id,ids[0]);
  await choosePlan();
  const match=find("#cohort-match");
  assert.match(await match.innerText(),/已匹配 11 份 · 缺失或未就绪 0 份/);
  assert.equal(await match.locator("li").count(),11);
  assert.equal(await picker().inputValue(),"");
  assert.deepEqual(await assignments(),original);
  assert.equal(await find("#cohort-output > *").count(),0);
  await click("discard");
  assert.deepEqual(await assignments(),original);
  assert.equal(await match.locator("button").count(),0);

  const absent=structuredClone(plan);
  absent.groups[0].members[0].id="0".repeat(32);
  absent.groups[1].members[0].id=pending;
  await picker().setInputFiles(localPlan(absent));
  await ready("#cohort-match .cohort-matches");
  assert.match(await match.innerText(),/已匹配 9 份 · 缺失或未就绪 2 份/);
  assert.equal(await match.locator("li .warn").count(),2);
  assert((await match.innerText()).includes("0".repeat(32)));
  assert((await match.innerText()).includes(pending));
  assert(await find('[data-action="cohort-adopt"]').isDisabled());
  assert.deepEqual(await assignments(),original);
  await page.setViewportSize(mobile);
  await capture("load-missing-390",".cohort-load");
  await page.setViewportSize(desktop);

  step("strict local byte and field validation, no file data or filenames sent");
  const wrong=change=>{
    const altered=structuredClone(plan);
    change(altered,altered.groups[0],altered.groups[0].members);
    return localPlan(altered);
  };
  const invalid=[
    join(base,"val-evidence.json"),
    localFile(Buffer.alloc(32769,32)),
    localFile(Buffer.concat([Buffer.from([239,187,191]),bytes])),
    localFile(Buffer.from([255,254,123,0,125,0])),
    localFile(bytes.subarray(0,-1)),
    localFile(Buffer.from(bytes.toString().replace('"step": 42','"step": 42,\n  "step": 42'))),
    localFile(Buffer.from(bytes.toString().replace('"step": 42','"step": 42.0'))),
    wrong(d=>{d.extra="local-only-plan.json";}),
    wrong(d=>{d.step=true;}),
    wrong(d=>{d.metric="samples";}),
    wrong(d=>{d.split="train";}),
    wrong(d=>{d.axis="model";}),
    wrong(d=>{d.groups.length=1;}),
    wrong((d,g)=>{g.label=d.groups[1].label;}),
    wrong((d,g)=>{g.label="https://example.invalid";}),
    wrong((d,g)=>{g.label="../outside";}),
    wrong((d,g)=>{g.label="bearer synthetic";}),
    wrong((d,g)=>{g.path="local-only-plan.json";}),
    wrong((d,g)=>{g.members=[];}),
    wrong((d,g,m)=>{m[0].id=d.groups[1].members[0].id;}),
    wrong((d,g,m)=>{m[0].unit=m[1].unit;}),
    wrong((d,g,m)=>{m[0].unit=1000000;}),
    wrong((d,g,m)=>{m[0].segment=false;}),
    wrong((d,g,m)=>{m[0].segment=64;}),
    wrong((d,g,m)=>{m[0].id=[ids[0]];}),
    wrong((d,g,m)=>{m[0].token="synthetic";})
  ];
  for (const source of invalid) {
    await picker().setInputFiles(source);
    await ready('#cohort-match [role="alert"]');
    assert.equal(await match.locator("button").count(),0);
    assert.deepEqual(await assignments(),original);
    assert.doesNotMatch(await match.innerText(),/local-only-plan|synthetic|example\.invalid|outside/);
  }
  assert.equal(actions.length,before);

  step("explicit adoption requires new preview and consent");
  await choosePlan();
  await capture("load-matched",".cohort-load");
  await click("adopt");
  assert.equal(actions.length,before);
  assert.equal(await input("step").inputValue(),"42");
  assert.equal(await input("file-0-0").inputValue(),ids[0]);
  assert.equal(await input("segment-0-0").inputValue(),"1");
  assert.equal(await find("#cohort-review,#cohort-result,#cohort-confirm").count(),0);
  const checked=await compare("reloaded","RANKED");
  assert.deepEqual(requests().at(-1).design,plan);
  assert.equal(checked.evidence,JSON.parse(readFileSync(join(base,"val-evidence.json"),"utf8")).result.evidence);
  assert(!JSON.stringify(actions).includes("local-only-plan"));
}

// Delay one local file read in Chromium to exercise races without waiting for disk timing.
async function holdRead() {
  await page.evaluate(()=>{
    const original=File.prototype.arrayBuffer;
    File.prototype.arrayBuffer=function() {
      File.prototype.arrayBuffer=original;
      return new Promise(resolve=>{ window.releaseFile=async()=>resolve(await original.call(this)); });
    };
  });
  await picker().setInputFiles(designFile());
  await find("#cohort-match").filter({hasText:"正在本机检查方案"}).waitFor();
}
async function releaseRead() {
  await page.evaluate(async()=>{ await window.releaseFile();delete window.releaseFile; });
  assert.equal(await find("#cohort-match .cohort-matches").count(),0);
  assert.equal(await find("#cohort-output > *").count(),0);
}
async function staleReads() {
  step("replaced, cancelled, edited, navigated, and disconnected file reads");
  const before=actions.length;
  await holdRead();
  await picker().setInputFiles(join(base,"test-design.json"));
  await ready("#cohort-match .cohort-matches");
  await page.evaluate(async()=>{ await window.releaseFile();delete window.releaseFile; });
  assert.match(await find("#cohort-match").innerText(),/折号配对.*测试集/);
  await click("discard");
  await holdRead();
  await click("discard");
  await releaseRead();
  await holdRead();
  await input("label-0").fill("新基线");
  await releaseRead();
  assert.equal(await input("label-0").inputValue(),"新基线");
  assert.equal(actions.length,before);
  await holdRead();
  await find('main a[href="#measurements"]').click();
  await ready("#series-import");
  await page.goBack();
  await ready("#cohort-design");
  await releaseRead();
  assert.equal(await input("label-0").inputValue(),"新基线");
  await holdRead();
  intercept={action:"health",send:route=>route.abort()};
  await find('.toolbar [data-action="reload"]').click();
  await find("#local-warning").filter({hasText:"CONNECTION_LOST"}).waitFor();
  await releaseRead();
  await find('#local-warning [data-action="reload"]').click();
  await ready("#cohort-design");
  assert.equal(await input("label-0").inputValue(),"新基线");
}

async function boundaries() {
  step("late response and superseded confirmation");
  await input("step").fill("42");
  let release;
  const pending=new Promise(resolve=>{ release=resolve; });
  intercept={action:"series-cohort",send:async route=>{
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    await pending;
    await route.fulfill({response});
    await response.dispose();
  }};
  const sent=page.waitForRequest(req=>req.url().endsWith("/v1/action") &&
    req.postDataJSON().action==="series-cohort");
  await find('#cohort-design [type="submit"]').click();
  await sent;
  await input("axis").selectOption("fold");
  release();
  await ready();
  assert.equal(await find("#cohort-output > *").count(),0);
  await review();
  await find("#cohort-consent").check();
  await input("label-0").fill("修订基线");
  assert.equal(await find("#cohort-confirm").count(),0);

  step("server rejection of a mismatched review digest");
  await review();
  await find("#cohort-consent").check();
  intercept={action:"series-cohort",send:(route,args)=>route.continue({
    postData:JSON.stringify({action:"series-cohort",args:{...args,reviewed:"0".repeat(64)}})
  })};
  await find("#cohort-confirm").click();
  await find("dialog[open]").filter({hasText:"COHORT_REVIEW_REQUIRED"}).waitFor();
  assert.equal(await find("#cohort-output > *").count(),0);
  await find("#dialog-close").click();
  await ready();

  step("unexpected response fields prevent display and download");
  for (const inner of [true,false]) {
    await review();
    await find("#cohort-consent").check();
    intercept={action:"series-cohort",send:async route=>{
      const response=await route.fetch({maxRedirects:0,maxRetries:0});
      const packet=await response.json();
      (inner?packet.result.result.cells[0]:packet).unexpected="redacted";
      await route.fulfill({response,json:packet});
      await response.dispose();
    }};
    await find("#cohort-confirm").click();
    await find("#local-warning").filter({hasText:"COHORT_CHANGED"}).waitFor();
    assert.equal(await find("#cohort-output > *").count(),0);
    assert.equal(await find('[data-action="cohort-evidence"]').count(),0);
    assert.doesNotMatch(await find("main").innerText(),/redacted/);
    await find('#local-warning [data-action="reload"]').click();
    await ready("#cohort-design");
    assert.equal(await input("label-0").inputValue(),"修订基线");
  }
  step("simulated service without the optional cohort capability");
  const before=requests().length;
  intercept={action:"health",send:async route=>{
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    const packet=await response.json();
    packet.result.features=packet.result.features.filter(name=>name!=="local-cohort-1");
    await route.fulfill({response,json:packet});
    await response.dispose();
  }};
  await find('.toolbar [data-action="reload"]').click();
  await ready("#series-import");
  assert.equal(await find('[href="#cohort"],#cohort-design').count(),0);
  assert.equal(requests().length,before);
  assert.equal(intercept,null);
  assert.equal(cli("projects").projects.length,0);
  assert.equal(cli("tasks").items.length,0);
  assert.equal(cli("grants").grants.length,0);
  assert.deepEqual(issues,[]);
}

try {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  const files=await prepare();
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  await pair();
  await setup(files);
  await exercise();
  await reloadPlan(files);
  await staleReads();
  await boundaries();
  await page.close();
  stop();
  console.log("Cohort passed · 22 isolated imports, 3 groups, design reload, Python digest replay, desktop and 390px.");
} catch (error) {
  console.error("Cohort failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-cohort\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try { stop(); } catch { console.error("Stop not verified");process.exitCode=1; }
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-cohort-")) {
    rmSync(base,{recursive:true});
  }
}
