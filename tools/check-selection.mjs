/** Exercise validation-only step selection against a disposable controller and real Chromium.
 * node tools/check-selection.mjs --source
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-selection.mjs --require-wheel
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
const {source,schema}=browserOptions(27);
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
const base=mkdtempSync(join(tmpdir(),"lm-selection-"));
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
  console.log("Selection · %s at %d ms",stage,Date.now()-since);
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

const originals=new Map();
const sha=bytes=>createHash("sha256").update(bytes).digest("hex");
function upload(index) {
  const segment=index===0?1:0;
  const rows=[{segment:0,split:"train",step:0,loss:10+index}];
  // An undeclared step, a tie at zero, and a tempting but unselected test score.
  for (const step of [0,2,5]) {
    if (step===5 && index===2) continue;
    const loss=step===2?0.01:step===0?(index?2:1):index===3?null:1;
    rows.push({segment,step,split:"val",loss,accuracy:step===0?0.25:0.875});
    if (step===5 && index===6) continue;
    const accuracy=step===2 || (!index && step===5)?0.943210123:
      !index?1e-8:step===0?0.75:index===7?null:index===5?0.25:0.5;
    rows.push({segment,step,split:"test",loss:.25*(index+1),accuracy});
  }
  const format=index%2?"jsonl":"csv";
  const keys=["segment","split","step","loss","accuracy"];
  const lines=format==="csv"?[keys.join(","),...rows.map(r=>keys.map(k=>r[k] ?? "").join(","))]:
    rows.map(r=>JSON.stringify(r));
  const content=Buffer.from(lines.join(format==="csv"?"\r\n":"\n"),"utf8");
  const label="测试资料 "+index;
  const path=join(base,label+"."+format);
  writeFileSync(path,content,{flag:"wx",mode:0o600});
  const hash=sha(content);
  const {series}=cli("series-import","--format",format,"--file",path,"--label",label,
    "--accept",hash,"--request",randomBytes(16).toString("hex"));
  assert.equal(series.sha256,hash);
  originals.set(series.id,content);
  return series.id;
}

async function prepare() {
  step("CSV and JSONL on the isolated controller");
  const ids=Array.from({length:9},(_,i)=>upload(i));
  const deadline=Date.now()+45000;
  while (true) {
    const {items,budget}=cli("series-list","--limit","20");
    assert.equal(items.length,9);
    if (items.every(item=>item.state==="READY")) return {ids,budget};
    assert(!items.some(item=>item.error) && Date.now()<deadline);
    await new Promise(resolve=>setTimeout(resolve,160));
  }
}

const find=selector=>page.locator(selector);
const input=name=>find('#cohort-design [name="'+name+'"]');
const click=(name,value="")=>find('[data-action="cohort-'+name+'"][data-value="'+value+'"]').first().click();
const requests=()=>actions.filter(a=>a.action==="series-select").map(a=>a.args);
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
      if (!["health","projects","tasks","plans","series-list","series-select"].includes(action)) {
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
  if (shots) await page.screenshot({path:join(shots,"selection-"+name+".png"),animations:"disabled"});
}

async function downloaded(name,action) {
  const count=actions.length;
  const [download]=await Promise.all([page.waitForEvent("download"),click(action)]);
  assert.equal(download.suggestedFilename(),"labmoor-selection-"+action+".json");
  const path=join(base,name+"-"+action+".json");
  await download.saveAs(path);
  assert.equal(actions.length,count);
  return {path,body:JSON.parse(readFileSync(path,"utf8"))};
}

async function assign(group,index,id,unit) {
  if (index) await click("add",String(group));
  const key=group+"-"+index;
  await input("file-"+key).selectOption(id);
  await input("unit-"+key).fill(String(unit));
}

const submit=()=>find('#cohort-design [type="submit"]').click();
async function setup({ids}) {
  step("keyboard navigation, explicit segment, strict step input");
  await find('nav a[href="#measurements"]').click();
  await ready("#series-import");
  await find('a[href="#selection"]').press("Enter");
  await ready("#cohort-design");
  await input("label-0").fill("原方案");
  await input("label-1").fill("调整方案");
  await assign(0,0,ids[0],0);
  assert.equal(await find('[data-action="cohort-segments"]').count(),0);
  await input("segment-0-0").fill("1");
  await assign(1,0,ids[4],0);
  for (const value of ["0","0,0","2,0","-1,5","0,,5","0,1e1","0,1,2,3,4,5,6,7,8","1,9007199254740992"]) {
    await input("steps").fill(value);
    await submit();
    await ready("#cohort-warning .note");
    assert.match(await find("#cohort-warning").innerText(),/严格递增/);
    assert.equal(await page.evaluate(()=>document.activeElement.name),"steps");
  }
  assert.equal(requests().length,0);
  await input("steps").fill("0， 5");
  await assign(0,1,ids[1],7);
  await assign(1,1,ids[5],7);
  await capture("editor","#cohort-design");
  await page.setViewportSize(mobile);
  await capture("editor-390","#cohort-design");
  await page.setViewportSize(desktop);
  for (const [i,unit] of [10,11].entries()) {
    await assign(0,2+i,ids[2+i],unit);
    await assign(1,2+i,ids[6+i],unit);
  }
  await assign(1,4,ids[8],12);
}

async function review() {
  const count=requests().length;
  await find('#cohort-design [type="submit"]').click();
  await ready("#cohort-review");
  assert.equal(requests().length,count+1);
  assert.deepEqual(Object.keys(requests().at(-1)),["design"]);
  assert(await find("#cohort-confirm").isDisabled());
  assert.equal(await find("#cohort-review article").count(),9);
  assert.equal(await find("#cohort-review article code").count(),27);
  assert.equal(await find("#cohort-result").count(),0);
  assert.equal(await find('[data-action="cohort-evidence"]').count(),0);
  assert.equal(await page.evaluate(()=>document.activeElement.id),"cohort-review");
  assert.doesNotMatch(await find("#cohort-review .cohort-sources").innerText(),/测试集|0\.943210123|并列|取首步/);
  return find("#cohort-review .cohort-digest").innerText();
}

async function compare(name,verdict) {
  const reviewed=await review();
  if (name==="base") await capture("review","#cohort-review");
  const design=await downloaded(name,"design");
  assert.deepEqual(design.body,requests().at(-1).design);
  const first=cli("series-select","--design",design.path);
  assert.equal(first.preview.digest,reviewed);
  assert.deepEqual(Object.keys(first).sort(),["ok","preview"]);
  await find("#cohort-consent").check();
  await find("#cohort-confirm").press("Enter");
  await ready("#cohort-result");
  assert.deepEqual(requests().at(-1),{design:design.body,reviewed});
  assert.equal(await page.evaluate(()=>document.activeElement.id),"cohort-result");
  const packet=await downloaded(name,"evidence");
  const {preview,result}=packet.body;
  assert.deepEqual(preview,first.preview);
  assert.equal(result.verdict,verdict);
  assert.deepEqual(cli("series-select","--verify",packet.path),{
    ok:true,verified:true,digest:reviewed,evidence:result.evidence,sources:9,common:result.common.length
  });
  assert.equal(await find("#cohort-result > .cohort-digest").innerText(),result.evidence);
  assert.equal(await find(".selection-cell").count(),10);
  assert(result.groups.every(g=>g.rank===null));
  assert.doesNotMatch(await find(".cohort-table").first().innerText(),/名次/);
  assert.match(await find("#cohort-result").innerText(),/测试集只做描述/);
  for (const cell of result.cells) {
    for (const point of [...cell.checks,cell.test].filter(Boolean)) {
      if (point.status==="NO_STEP") {
        assert.equal(point.sha256,null);
        continue;
      }
      const file=originals.get(cell.id);
      assert.equal(file.subarray(0,point.offset).toString().split("\n").length,point.line);
      assert.equal(sha(file.subarray(point.offset,point.offset+point.length)),point.sha256);
    }
  }
  await capture(name,"#cohort-result");
  return result;
}

async function exercise() {
  step("validation loss, earliest tie, exact test coverage and CLI evidence replay");
  const result=await compare("base","DESCRIPTIVE");
  assert.deepEqual(result.common,[0,7]);
  assert.deepEqual(result.excluded,[10,11,12]);
  assert.equal(result.selection_direction,"minimize");
  assert.equal(result.direction,"maximize");
  assert.deepEqual(result.cells.map(c=>c.status),["OK","OK","INCOMPLETE_VAL","INCOMPLETE_VAL","NO_MEMBER",
    "OK","OK","NO_TEST_STEP","NO_TEST_VALUE","OK"]);
  assert.deepEqual(result.cells.map(c=>c.chosen),[0,5,null,null,null,5,5,5,5,5]);
  assert.equal(result.cells[0].tied,2);
  assert.equal(result.cells[0].test.value,1e-8);
  assert.deepEqual(result.cells[0].checks.map(c=>c.step),[0,5]);
  assert.deepEqual(result.cells.slice(2,4).map(c=>c.checks[1].status),["NO_STEP","NO_VALUE"]);
  assert.deepEqual(result.groups.map(g=>g.available),[2,3]);
  const raw=readFileSync(join(base,"base-evidence.json"),"utf8");
  assert.match(raw,/"value":1\.0/);
  assert.match(raw,/"value":1e-08/);
  assert.doesNotMatch(raw,/943210123/);
  const matrix=await find(".cohort-matrix").innerText();
  for (const phrase of ["未分配文件","验证记录不全","所选步缺测试行","所选步缺测试指标","选步 0","并列取最早"])
    assert(matrix.includes(phrase));
  await find(".selection-cell summary").first().press("Enter");
  assert.equal(await find(".selection-cell").first().locator("code").count(),3);
  assert.equal(await find(".selection-cell code").first().textContent(),result.cells[0].checks[0].sha256);
  await capture("rows",".cohort-matrix");
  await find('[data-action="theme"]:visible').first().click();
  await page.setViewportSize(mobile);
  await capture("summary-390","#cohort-result");
  await capture("matrix-390",".cohort-matrix");
  await find(".selection-verify summary").press("Enter");
  assert.match(await find(".selection-verify").innerText(),/series-select --verify/);
  step("fold assignments, reversed metric directions and insufficient pairs");
  await input("axis").selectOption("fold");
  assert.equal(await find("#cohort-output > *").count(),0);
  await input("select").selectOption("accuracy");
  await input("measure").selectOption("loss");
  const fold=await compare("fold-390","DESCRIPTIVE");
  assert.equal(fold.selection_direction,"maximize");
  assert.equal(fold.direction,"minimize");
  assert.equal(fold.cells[0].chosen,5);
  assert.equal(fold.cells[0].test.value,.25);
  assert.equal(fold.groups[1].wins,0);
  await input("steps").fill("0, 9007199254740991");
  const sparse=await compare("sparse-390","INSUFFICIENT");
  assert.deepEqual(sparse.common,[]);
  assert(sparse.groups.every(g=>g.mean===null && !g.n));
  assert.match(await find("#cohort-result").innerText(),/至少需要 2/);
  await page.setViewportSize(desktop);
}

const picker=()=>find("#cohort-file");
const state=()=>find("#cohort-design").evaluate(form=>Array.from(new FormData(form)));
const localPlan=data=>({name:"local-plan.json",mimeType:"application/json",
  buffer:Buffer.from(typeof data==="string"?data:JSON.stringify(data,null,2)+"\n","utf8")});

async function reloadPlan() {
  step("local design import, missing sources, explicit adoption, separate same-step draft");
  const original=await state();
  const before=actions.length;
  const file=join(base,"base-design.json");
  const bytes=readFileSync(file,"utf8"),plan=JSON.parse(bytes);
  for (const bad of [join(base,"base-evidence.json"),localPlan({...plan,step:5}),
    localPlan({...plan,steps:[0,true]}),localPlan({...plan,steps:[5,5]}),localPlan({...plan,steps:[5,0]}),
    localPlan({...plan,select:"test"}),localPlan({...plan,measure:["accuracy"]}),
    localPlan(bytes.replace('"axis": "seed"','"axis": "seed",\n  "axis": "seed"'))]) {
    await picker().setInputFiles(bad);
    await ready("#cohort-match [role=alert]");
    assert.deepEqual(await state(),original);
    assert.equal(await find("#cohort-output > *").count(),0);
    assert.equal(await find('[data-action="cohort-adopt"]').count(),0);
  }
  const absent=structuredClone(plan);
  absent.groups[0].members[0].id="0".repeat(32);
  await picker().setInputFiles(localPlan(absent));
  await ready("#cohort-match .cohort-matches");
  assert.match(await find("#cohort-match").innerText(),/已匹配 8 份 · 缺失或未就绪 1 份/);
  assert(await find('[data-action="cohort-adopt"]').isDisabled());
  await click("discard");
  const [chooser]=await Promise.all([page.waitForEvent("filechooser"),click("load")]);
  await chooser.setFiles(file);
  await ready("#cohort-match .cohort-matches");
  assert.deepEqual(await state(),original);
  await click("adopt");
  assert.equal(await input("axis").inputValue(),"seed");
  assert.equal(await input("steps").inputValue(),"0, 5");
  assert.equal(await find("#cohort-output > *").count(),0);
  assert.equal(actions.length,before);
  await review();
  assert.deepEqual(requests().at(-1).design,plan);
  await find("#cohort-consent").check();
  await find('main a[href="#measurements"]').click();
  await ready("#series-import");
  await find('a[href="#cohort"]').click();
  await ready("#cohort-design");
  assert.equal(await input("step").inputValue(),"");
  assert.equal(await input("file-0-0").inputValue(),"");
  await picker().setInputFiles(file);
  await ready("#cohort-match [role=alert]");
  await page.goBack();
  await ready("#series-import");
  await page.goBack();
  await ready("#cohort-design");
  assert.equal(await input("steps").inputValue(),"0, 5");
  assert.equal(await find("#cohort-output > *").count(),0);
}

async function boundaries() {
  step("late response and superseded confirmation");
  let release;
  const pending=new Promise(resolve=>{ release=resolve; });
  intercept={action:"series-select",send:async route=>{
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    await pending;
    await route.fulfill({response});
    await response.dispose();
  }};
  const sent=page.waitForRequest(req=>req.url().endsWith("/v1/action") &&
    req.postDataJSON().action==="series-select");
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
  intercept={action:"series-select",send:(route,args)=>route.continue({
    postData:JSON.stringify({action:"series-select",args:{...args,reviewed:"0".repeat(64)}})
  })};
  await find("#cohort-confirm").click();
  await find("dialog[open]").filter({hasText:"SELECTION_REVIEW_REQUIRED"}).waitFor();
  assert.equal(await find("#cohort-output > *").count(),0);
  await find("#dialog-close").click();
  await ready();

  step("simulated changed receipts and malformed evidence are not displayed or saved");
  for (const fault of ["receipt","digest","format","duplicate","extra","rank","test-step","hash","bytes"]) {
    const preview=["receipt","digest","format","duplicate"].includes(fault);
    if (!preview) {
      await review();
      await find("#cohort-consent").check();
    }
    intercept={action:"series-select",send:async route=>{
      const response=await route.fetch({maxRedirects:0,maxRetries:0});
      const raw=await response.text();
      const {result:packet}=JSON.parse(raw);
      const first=packet.result?.cells[0];
      const body=fault==="receipt"?raw.replace(packet.preview.sources[0].receipt,"0".repeat(64)):
        fault==="digest"?raw.replace(packet.preview.digest,"0".repeat(64)):
        fault==="format"?raw.replace("local-selection-1","local-cohort-1"):
        fault==="duplicate"?raw.replace('"axis":"fold"','"axis":"seed","axis":"fold"'):
        fault==="extra"?raw.replace('"chosen":0','"unexpected":"redacted","chosen":0'):
        fault==="rank"?raw.replace('"rank":null','"rank":1'):
        fault==="test-step"?raw.replace(/"test":\{[^}]+\}/,'"test":'+JSON.stringify({...first.test,step:5})):
        fault==="hash"?raw.replace(packet.result.evidence,"0".repeat(64)):
        raw.replace('"value":1.0','"value":1.00');
      assert.notEqual(body,raw);
      await route.fulfill({response,body});
      await response.dispose();
    }};
    if (preview) await submit();
    else await find("#cohort-confirm").click();
    await find("#local-warning").filter({hasText:"SELECTION_CHANGED"}).waitFor();
    assert.equal(await find("#cohort-output > *").count(),0);
    assert.equal(await find('[data-action="cohort-evidence"]').count(),0);
    assert.doesNotMatch(await find("main").innerText(),/redacted/);
    await find('#local-warning [data-action="reload"]').click();
    await ready("#cohort-design");
    assert.equal(await input("label-0").inputValue(),"修订基线");
  }
  step("simulated service without the optional selection capability");
  const before=requests().length;
  intercept={action:"health",send:async route=>{
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    const packet=await response.json();
    packet.result.features=packet.result.features.filter(name=>name!=="local-selection-1");
    await route.fulfill({response,json:packet});
    await response.dispose();
  }};
  await find('.toolbar [data-action="reload"]').click();
  await ready("#series-import");
  assert.equal(await find('[href="#selection"],#cohort-design').count(),0);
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
  await reloadPlan();
  await boundaries();
  assert.deepEqual(cli("series-list").budget,files.budget);
  await page.close();
  stop();
  console.log("Selection passed · 9 isolated imports, design reload, CLI replay, desktop and 390px.");
} catch (error) {
  console.error("Selection failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-selection\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try { stop(); } catch { console.error("Stop not verified");process.exitCode=1; }
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-selection-")) {
    rmSync(base,{recursive:true});
  }
}
