/** Compare two private measurement sources against a disposable controller and real Chromium.
 * node tools/check-alignment.mjs --source
 * LABMOOR_TEST_PYTHON=/absolute/candidate/python node tools/check-alignment.mjs --require-wheel
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {createHash,randomBytes} from "node:crypto";
import {existsSync,mkdtempSync,readFileSync,realpathSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

const source=process.argv[2]==="--source";
const older=["--dev14","--dev15"].includes(process.argv[3]);
assert(process.argv.length===(older?4:3) && (source || process.argv[2]==="--require-wheel"));
const schema=process.argv[3]==="--dev15"?8007:older?8006:8008;
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
const base=mkdtempSync(join(tmpdir(),"lm-alignment-"));
const home=join(base,"比较 & 步号");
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
let drop=false,dropped=false;
function step(label) {
  stage=label;
  console.log("Alignment · %s at %d ms",stage,Date.now()-since);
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
  await page.screenshot({path:join(shots,"local-alignment-"+name+".png"),animations:"disabled",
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
      if (name==="series-compare-export" && drop) {
        // Deliver the original request once. Drop its genuine successful response only.
        drop=false;
        const response=await route.fetch({maxRedirects:0,maxRetries:0});
        dropped=response.ok();
        await response.dispose();
        return route.abort("connectionclosed");
      }
    }
    return route.continue();
  });
  await page.goto(pathToFileURL(join(home,launcher)).href,{waitUntil:"commit"});
  await ready();
  assert(!page.url().includes("pair="));
}

const requests=name=>actions.filter(a=>a.name===name).map(a=>a.args);
const compare="series-compare",publish="series-compare-export";
const digest=data=>createHash("sha256").update(data).digest("hex");
const request=()=>randomBytes(16).toString("hex");
const visibleRows=()=>find("[data-align-step]").evaluateAll(rows=>rows.map(r=>Number(r.dataset.alignStep)));
const wait=ms=>new Promise(done=>setTimeout(done,ms));

function upload(rows,fmt,label) {
  const keys=["segment","split","step","loss","f1","samples"];
  const lines=fmt==="csv"?[keys.join(","),...rows.map(r=>keys.map(k=>r[k] ?? "").join(","))]:
    rows.map(r=>JSON.stringify(r));
  const source=Buffer.from(lines.join(fmt==="csv"?"\r\n":"\n"),"utf8");
  const path=join(base,label+"."+fmt);
  writeFileSync(path,source,{flag:"wx",mode:0o600});
  const args=["series-import","--format",fmt,"--file",path,"--label",label];
  if (rows.length>1) {
    const preview=cli(...args).preview;
    assert.equal(preview.sha256,digest(source));
    assert.equal(preview.summary.rows,rows.length);
  }
  const {series}=cli(...args,"--accept",digest(source),"--request",request());
  assert.equal(series.received,source.length);
  return series;
}

function points(right) {
  const values=right?[[0,.39],[1,.48],[3,null],[4,.25],[5,null],[6,null],[8,0]]:
    [[0,.36],[1,.51],[2,null],[3,.125],[5,null],[6,.375],[8,0]];
  const peak=Number.MAX_VALUE,tiny=Number.MIN_VALUE,last=Number.MAX_SAFE_INTEGER;
  return [
    {segment:0,split:"train",step:0,loss:1},
    ...values.map(([step,f1])=>({segment:0,split:"val",step,f1,loss:1})),
    {segment:1,split:"val",step:1000,loss:1,f1:.5},
    ...Array.from({length:257},(_,step)=>({
      segment:2,split:"val",step,loss:1/(step+1),
      f1:step%(right?35:51)===(right?10:19)?null:
        Number((.68-.4*Math.exp(-step/57)+.08*Math.cos(step/(right?14:16))+(right ? .06 : 0)).toFixed(4))
    })),
    ...[right?tiny:peak,right?peak:tiny,right?tiny:0].map((loss,i)=>({
      segment:3,split:"val",step:last-2+i,loss
    })),
    {segment:4,split:"val",step:0,samples:right?last:0}
  ];
}

async function prepare() {
  step("CLI imports, 21 verified files across two pages, one waiting");
  const b=upload(points(true),"jsonl","增强方案");
  let other;
  for (let i=0;i<19;i++) other=upload([{step:i,split:"test",uar:.5}],"jsonl","试验 "+i);
  const a=upload(points(false),"csv","原始方案");
  const end=Date.now()+45000;
  while (true) {
    const rows=cli("series-list","--limit","50").items;
    assert.equal(rows.length,21);
    if (rows.every(x=>x.state==="READY")) break;
    assert(Date.now()<end,"Verification timeout");
    await wait(120);
  }
  assert.equal(cli("pause").mode,"PAUSED");
  const queued=upload([{step:100,split:"test",uar:.5}],"jsonl","等待核验");
  assert.equal(queued.state,"QUEUED");
  return {a,b,other,queued};
}
function query(a,b,left=0,right=0,metric="f1") {
  const args={baseline:a.id,candidate:b.id,baseline_segment:left,candidate_segment:right,split:"val",metric};
  const cliArgs=Object.entries(args).flatMap(([k,v])=>["--"+k.replaceAll("_","-"),String(v)]);
  const {preview}=cli(compare,...cliArgs);
  const data=cli(compare,...cliArgs,"--reviewed",preview.digest);
  return {...data,args};
}
async function select(id,value) {
  await find("#"+id).selectOption(String(value));
  await ready();
  assert.equal(await find("#"+id).inputValue(),String(value));
  await width();
}
async function confirm() {
  assert(await find("#dialog-approve").isDisabled());
  await find("#acknowledge").check();
  await find("#dialog-approve").click();
}
async function dismiss() {
  await find("#dialog-close").click();
  await ready();
}
async function review(data,cancel=false) {
  const before=requests(compare).length;
  await action("align-preview");
  await find("dialog[open] #align-digest").waitFor();
  await width();
  assert.deepEqual(requests(compare).at(-1),data.args);
  assert.equal(await find("#align-digest").textContent(),data.preview.digest);
  for (const side of [data.preview.baseline,data.preview.candidate]) {
    for (const value of [side.id,side.sha256,side.receipt]) {
      assert.equal(await find('#dialog [data-value="'+value+'"]').count()>=1,true);
    }
  }
  if (cancel) {
    await capture("review");
    await dismiss();
    assert.equal(requests(compare).length,before+1);
    assert.equal(await find("#align-summary").count(),0);
    return;
  }
  await confirm();
  await find('#align-summary[data-evidence="'+data.comparison.evidence+'"]').waitFor();
  await ready();
  assert.equal(requests(compare).length,before+2);
  const read=requests(compare).at(-1);
  assert.deepEqual(read,{...data.args,reviewed:data.preview.digest,limit:Number(await find("#align-limit").inputValue())});
  const c=data.comparison;
  for (const k of ["n","total","neither","candidate_only","baseline_only"]) {
    assert.equal(Number(await find('[data-count="'+k+'"]').textContent()),c[k]);
  }
  assert.equal(await find("[data-sampling]").getAttribute("data-sampling"),c.sampling);
  assert.deepEqual(await visibleRows(),data.items.slice(0,read.limit).map(r=>r.step));
  await checkChart(c);
  await width();
}
async function checkChart(comparison) {
  const points=comparison.samples;
  const html=await find("#align-graph").innerHTML();
  assert(!/NaN|Infinity/.test(html));
  for (const key of ["baseline","candidate","delta"]) {
    const expected=points.map((p,i)=>{
      const prev=points[i-1];
      if (p[key]===null) return "";
      return prev && prev[key]!==null && prev.index+1===p.index && prev.step+1===p.step?"L":"M";
    }).join("");
    const path=find('[data-align-path="'+key+'"]');
    if (!expected) {assert.equal(await path.count(),0);continue;}
    assert.equal((await path.getAttribute("d")).replace(/[^ML]/g,""),expected);
  }
}
async function startComparison({a,b,other,queued}) {
  await pair();
  await find('nav a[href="#measurements"]').click();
  await find("#series-import").waitFor();
  await ready();
  assert.equal(await find('[data-series="'+b.id+'"]').count(),0);
  await find('a[href="#measurement/'+a.id+'"]').first().click();
  await find("#series-chart").waitFor();
  await ready();
  await select("series-split","val");
  await select("series-metric","f1");
  const start=requests("series-list").length;
  await find('a[href="#alignment/'+a.id+'"]').click();
  await find("#align-candidate").waitFor();
  await ready();
  const reads=requests("series-list").slice(start);
  assert.equal(reads.length,2);
  assert.deepEqual(reads[0],{limit:20});
  assert(reads[1].before>0 && reads[1].limit===20);
  assert.equal(await find("#align-baseline").inputValue(),a.id);
  assert.equal(await find("#align-metric").inputValue(),"f1");
  assert.equal(await find("#align-split").inputValue(),"val");
  assert.equal(await find("#align-baseline option").count(),21);
  assert.equal(await find('#alignment option[value="'+queued.id+'"]').count(),0);
  assert(await find('[data-action="align-preview"]').isDisabled());
  await select("align-candidate",other.id);
  assert(await find('[data-action="align-preview"]').isDisabled());
  assert((await find("#align-select").textContent()).includes("没有相同拆分"));
  await select("align-candidate",a.id);
  assert(await find('[data-action="align-preview"]').isDisabled());
  assert((await find("#align-select").textContent()).includes("同一片段"));
  assert.equal(requests(compare).length,0);
  await select("align-candidate",b.id);
  await capture("selection");
}

async function locate(step) {
  await find("#align-find input").fill(String(step));
  await find("#align-find input").press("Enter");
  await ready();
  assert.equal(requests(compare).at(-1).from_step,step);
  assert(!("after" in requests(compare).at(-1)));
}
async function sparse({a,b}) {
  step("strict preview consent, sparse union, zero cursor and original line references");
  const data=query(a,b);
  const c=data.comparison;
  assert.deepEqual([c.total,c.n,c.baseline_only,c.candidate_only,c.neither],[8,3,2,1,2]);
  await review(data,true);
  assert(!existsSync(join(home,"comparisons",c.evidence)));
  await review(data);
  await capture("sparse","#align-summary");
  const first=await find("[data-align-step='0'] td").allTextContents();
  assert.equal(first[2],"+"+(.39-.36));
  for (const [i,display,full] of [[0,"≈ -0.03",String(.48-.51)],[1,"≈ +0.03","+"+(.39-.36)]]) {
    const title=find(".align-highlight").nth(i);
    assert.equal(await title.locator(".align-rounded > [aria-hidden=true]").innerText(),display);
    assert.equal(await title.locator(".align-rounded").getAttribute("title"),full);
    assert((await title.ariaSnapshot()).includes(full));
  }
  const missing=await find("[data-align-step='2'] td").allTextContents();
  assert(missing[0].includes("缺此指标") && missing[1].includes("无记录"));
  assert.equal(missing[2],"—");
  await find('[data-value="baseline/3"]').click();
  await find("dialog[open]").waitFor();
  assert((await find("#dialog-title").textContent()).includes("第 5 行"));
  assert((await find("#dialog").textContent()).includes("缺此指标"));
  assert.deepEqual(requests("series-data").at(-1),{series:a.id,after:3,limit:1});
  await dismiss();
  await find('[data-value="candidate/1"]').click();
  await find("dialog[open]").waitFor();
  assert((await find("#dialog-title").textContent()).includes("第 2 行"));
  assert.deepEqual(requests("series-data").at(-1),{series:b.id,after:1,limit:1});
  await dismiss();
  await select("align-limit",1);
  assert.deepEqual(await visibleRows(),[0]);
  await action("align-next");
  await ready();
  assert.equal(requests(compare).at(-1).after,0);
  assert.deepEqual(await visibleRows(),[1]);
  await action("align-prev");
  await ready();
  assert(!("after" in requests(compare).at(-1)));
  assert.deepEqual(await visibleRows(),[0]);
  await locate(7);
  assert.deepEqual(await visibleRows(),[8]);
  assert((await find(".align-match").textContent()).includes("没有 step 7"));
  await locate(0);
  assert.deepEqual(await visibleRows(),[0]);
  await find("#align-find input").fill("9");
  await find("#align-find input").press("Enter");
  await find("dialog[open]").waitFor();
  await dismiss();
  assert.deepEqual(await visibleRows(),[0]);
  await find("#align-plot").press("Home");
  await find("#align-plot").press("ArrowRight");
  assert((await find("#align-plot").getAttribute("aria-valuetext")).includes("step 1，"));
  assert((await find(".align-marker .align-delta").innerText()).includes("≈ -0.03"));
  await find("#align-plot").press("Enter");
  await ready();
  assert.equal(requests(compare).at(-1).from_step,1);
  assert.deepEqual(await visibleRows(),[1]);
  await select("align-limit",20);
  await action("align-jump");
  await ready();
  assert.equal((await visibleRows())[0],c.low.step);
  await action("align-first");
  await ready();
  await action("theme");
  await page.setViewportSize(mobile);
  await capture("sparse-mobile","#align-summary");
  await capture("rows-mobile","#align-rows");
  await action("align-export");
  await find("dialog[open] #align-directory").waitFor();
  assert.equal(await find("#align-directory").textContent(),"comparisons/"+c.evidence);
  assert(await find("#dialog-approve").isDisabled());
  await capture("export-mobile");
  await dismiss();
  assert.equal(requests(publish).length,0);
  assert(!existsSync(join(home,"comparisons",c.evidence)));
  await action("align-export");
  await confirm();
  await find("#align-receipt").waitFor();
  await ready();
  await capture("receipt-mobile","#align-receipt");
  assert.deepEqual(requests(publish),[{...data.args,reviewed:data.preview.digest,evidence:c.evidence}]);
  const table=readExport(data);
  assert.deepEqual(table.rows,data.items);
  const csv=readFileSync(join(home,"comparisons",c.evidence,"aligned.csv"));
  assert.equal(await find('#align-receipt [data-value="'+digest(csv)+'"]').count(),1);
  assert.equal(await find('#align-receipt [data-value="'+c.evidence+'"]').count(),1);
}
function readExport(data) {
  const {evidence,...comparison}=data.comparison;
  const path=join(home,"comparisons",evidence);
  const json=readFileSync(join(path,"comparison.json"));
  assert.equal(digest(json),evidence);
  const content=JSON.parse(json.toString("utf8"));
  assert.deepEqual(content.preview,data.preview);
  assert.deepEqual(content.comparison,comparison);
  const csv=readFileSync(join(path,"aligned.csv"),"utf8");
  assert(!csv.includes(data.preview.baseline.label));
  assert(!csv.includes(data.preview.candidate.label));
  assert.equal(csv.trimEnd().split("\r\n").length,comparison.total+1);
  return content;
}

async function boundaries({a,b}) {
  step("same file, disjoint steps, extreme finite coordinates and safe integer endpoint");
  await select("align-candidate",a.id);
  assert.equal(await find("#align-summary").count(),0);
  assert(await find('[data-action="align-preview"]').isDisabled());
  await select("align-candidate-segment",1);
  const disjoint=query(a,a,0,1);
  assert.equal(disjoint.comparison.n,0);
  await review(disjoint);
  assert((await find("#align-summary").textContent()).includes("没有同一步"));
  assert.equal(await find(".align-highlight").count(),0);
  await capture("disjoint-mobile","#align-summary");
  await select("align-candidate",b.id);
  await select("align-baseline-segment",3);
  await select("align-candidate-segment",3);
  const extreme=query(a,b,3,3,"loss");
  assert.equal(extreme.comparison.low.delta,-Number.MAX_VALUE);
  assert.equal(extreme.comparison.high.delta,Number.MAX_VALUE);
  await review(extreme);
  assert.deepEqual(await find(".align-ticks span").allTextContents(),
    ["1.79769e+308","0","1.79769e+308","-1.79769e+308"]);
  assert.equal(await find(".align-highlight strong").last().innerText(),"+5e-324");
  await locate(Number.MAX_SAFE_INTEGER);
  assert.deepEqual(await visibleRows(),[Number.MAX_SAFE_INTEGER]);
  await capture("extremes-mobile","#align-summary");
  await select("align-baseline-segment",4);
  await select("align-candidate-segment",4);
  const integer=query(a,b,4,4,"samples");
  await review(integer);
  assert.equal(await find(".align-highlight strong").last().innerText(),"+"+Number.MAX_SAFE_INTEGER);
  assert.equal(await find(".align-rounded").count(),0);
  assert.equal(await find(".align-table td").last().textContent(),"+"+Number.MAX_SAFE_INTEGER);
}

async function sampled({a,b}) {
  step("sampled extrema, complete table pages, keyboard, publication lost after delivery");
  await select("align-baseline-segment",2);
  await select("align-candidate-segment",2);
  await select("align-metric","f1");
  const data=query(a,b,2,2);
  const c=data.comparison;
  assert.equal(c.total,257);
  assert.equal(c.sampling,"bucket_extrema");
  assert(c.samples.length<=128);
  await review(data);
  await capture("sampled-mobile","#align-summary");
  await page.setViewportSize(desktop);
  await action("theme");
  await capture("sampled","#align-summary");
  await select("align-limit",100);
  const seen=await visibleRows();
  while (!await find('[data-action="align-next"]').first().isDisabled()) {
    assert(seen.length<=c.total);
    await action("align-next");
    await ready();
    seen.push(...await visibleRows());
  }
  assert.deepEqual(seen,Array.from({length:257},(_,i)=>i));
  await find("#align-plot").press("End");
  await find("#align-plot").press("Enter");
  await ready();
  assert.deepEqual(await visibleRows(),[256]);
  await action("align-export");
  await find("dialog[open] #align-directory").waitFor();
  drop=true;
  await confirm();
  await find("#local-warning").filter({hasText:"CONNECTION_LOST"}).waitFor();
  assert(dropped);
  assert.equal(requests(publish).length,2);
  assert((await find("#local-warning").textContent()).includes("待核对"));
  assert(await find('[data-action="align-export"]').isDisabled());
  assert.equal(await find("#align-receipt").count(),0);
  assert.equal(readExport(data).rows.length,257);
  await find('#local-warning [data-action="reload"]').click();
  await ready();
  await find(".align-pending").waitFor();
  assert((await find(".align-pending").textContent()).includes(c.evidence));
  assert.equal(await find("#align-summary").count(),0);
  assert.equal(await find("#align-candidate").inputValue(),b.id);
  assert.equal(await find("#align-metric").inputValue(),"f1");
  assert.equal(requests(publish).length,2);
  await capture("unconfirmed");
  assert.equal(requests("series-source").length,0);
  assert.equal(cli("projects").projects.length,0);
  assert.equal(cli("tasks").items.length,0);
  assert.equal(cli("grants").grants.length,0);
  assert.deepEqual(issues,[]);
}
async function main() {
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
  await startComparison(files);
  await sparse(files);
  await boundaries(files);
  await sampled(files);
  await page.close();
  stop();
  console.log("Verified 22 files, 257 aligned rows, both exports, dropped receipt, desktop and 390px.");
}
try {
  await main();
} catch (error) {
  console.error("Alignment failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-alignment\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-alignment-")) {
    rmSync(base,{recursive:true});
  }
}
