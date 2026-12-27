/** Exercise the paired GUI against one disposable local-CPU service.
 * LABMOOR_TEST_PYTHON=/absolute/installed/python node tools/controller-browser.mjs
 * node tools/controller-browser.mjs --source   # explicit checkout mode
 * node tools/controller-browser.mjs <launcher-file>   # prepared empty test root
 * Add --dev7 through --dev22 to run against the corresponding older release.
 * LABMOOR_TEST_DEV7_PYTHON=/absolute/dev7/python ... --source --restore-dev7
 * LABMOOR_TEST_DEV8_PYTHON=/absolute/dev8/python ... --source --restore-dev8
 * LABMOOR_TEST_DEV9_PYTHON=/absolute/dev9/python ... --source --restore-dev9
 * LABMOOR_TEST_DEV10_PYTHON=/absolute/dev10/python ... --source --restore-dev10
 * LABMOOR_TEST_DEV11_PYTHON=/absolute/dev11/python ... --source --restore-dev11
 * LABMOOR_TEST_DEV12_PYTHON=/absolute/dev12/python ... --source --restore-dev12
 * LABMOOR_TEST_DEV13_PYTHON=/absolute/dev13/python ... --source --restore-dev13
 * LABMOOR_TEST_DEV14_PYTHON=/absolute/dev14/python ... --source --restore-dev14
 * LABMOOR_TEST_DEV15_PYTHON=/absolute/dev15/python ... --source --restore-dev15
 * LABMOOR_TEST_DEV22_PYTHON=/absolute/dev22/python ... --source --restore-dev22
 * LABMOOR_TEST_DEV19_PYTHON=/absolute/dev19/python ... --source --restore-dev19
 * LABMOOR_TEST_DEV18_PYTHON=/absolute/dev18/python ... --source --restore-dev18
 * LABMOOR_TEST_DEV17_PYTHON=/absolute/dev17/python ... --source --restore-dev17
 * Use matching interpreter builds and bundled training source for dev8 and newer.
 */
import {strict as assert} from "node:assert";
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {existsSync, mkdtempSync, readFileSync, realpathSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

import {previous as builds,current as latestSchema} from "./controller-releases.mjs";
const releases=Object.keys(builds).filter(key=>process.argv.includes("--"+key));
const restores=Object.keys(builds).filter(key=>process.argv.includes("--restore-"+key));
assert(releases.length<=1 && restores.length<=1);
const schema=builds[releases[0]] || latestSchema;
const legacy=schema===8001;
const upgrade=restores.length===1;
const oldSchema=builds[restores[0]];
const verifiable=oldSchema>=8002;
const previous=upgrade?process.env["LABMOOR_TEST_"+restores[0].toUpperCase()+"_PYTHON"]:null;
const entryArg=process.argv.slice(2).find(arg=>!/^--(?:restore-)?dev(?:[789]|1[0123456789]|20)$/.test(arg));
const source=entryArg==="--source";
const external=!!entryArg && !source;
const managed=!external;
if (upgrade) assert(managed && oldSchema<=schema && isAbsolute(previous || ""));
const python=process.env.LABMOOR_TEST_PYTHON ||
  (source && existsSync(".venv/p00q-dev/Scripts/python.exe")?
    resolve(".venv/p00q-dev/Scripts/python.exe"):"python");
const shots=process.env.LABMOOR_TEST_SHOTS;
const stop=managed || process.env.LABMOOR_TEST_STOP==="1";
const container=managed?mkdtempSync(join(tmpdir(),"labmoor-browser-")):null;
const home=container?join(container,"本机 CPU"):process.env.LABMOOR_TEST_HOME;
const canReopen=managed || !!(home && process.env.LABMOOR_TEST_PYTHON);
let started=false, stopped=false, browser;
let stage="setup";
let pages=0;
const errors=[];
const before=Date.now();
function step(name) {
  stage=name;
  console.log("Controller browser · %s at %d ms",name,Date.now()-before);
}
function command(executable,checkout,root,...args) {
  assert(root && isAbsolute(root));
  const entry=checkout?
    ["-c","import sys;sys.path.insert(0,sys.argv.pop(1));from labmoor.cli import main;sys.exit(main())",resolve("src")]:
    ["-m","labmoor"];
  const data=execFileSync(executable,["-I","-B",...entry,"controller","--home",root,...args],{
    windowsHide:true,timeout:60000,encoding:"utf8",stdio:["ignore","pipe","pipe"]
  });
  const result=JSON.parse(data);
  assert(result.ok);
  return result;
}
const cli=(...args)=>command(python,source,home,...args);
function completed(run,id) {
  const deadline=Date.now()+65000;
  let value;
  do {
    value=run("task","--task",id);
  } while (Date.now()<deadline && ["QUEUED","RUNNING"].includes(value.task.state));
  assert.equal(value.task.state,"SUCCEEDED");
  return value;
}
function launcher() {
  const {launcher}=cli("open","--no-browser");
  assert.match(launcher,/^research\/sessions\/open-[a-f0-9]{16}\.html$/);
  return join(home,launcher);
}
async function shot(page,name) {
  if (!shots) return;
  await page.evaluate(()=>window.scrollTo(0,0));
  await page.waitForFunction(()=>getComputedStyle(document.getElementById("notice")).opacity==="0");
  await page.screenshot({path:join(shots,"local-"+name+".png"),fullPage:!name.includes("mobile")});
}
async function width(page) {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
}
async function ready(page) {
  await page.locator("#shell:not([aria-busy]) .local-workspace").waitFor();
  assert.equal(await page.locator("#local-warning:not(:empty)").count(),0);
}
async function paired(path) {
  pages++;
  const page=await browser.newPage({viewport:{width:1440,height:980},locale:"zh-CN"});
  page.setDefaultTimeout(10000);
  page.on("pageerror",()=>errors.push("page"));
  page.on("dialog",async dialog=>{errors.push("dialog");await dialog.dismiss();});
  await page.context().route("**/*",route=>{
    const {protocol,hostname}=new URL(route.request().url());
    if (protocol==="file:" || protocol==="blob:" || (protocol==="http:"&&hostname==="127.0.0.1")) {
      return route.continue();
    }
    errors.push("nonlocal");
    return route.abort();
  });
  await page.goto(pathToFileURL(path).href,{waitUntil:"commit"});
  await ready(page);
  assert(!page.url().includes("pair="));
  await width(page);
  return page;
}
const act=(page,name)=>page.locator('button[data-action="'+name+'"]:visible').first().click();
const pairButton=(page,value)=>page.locator('#local-paired [data-action="paired"][data-value="'+value+'"]');
const show=(page,title)=>page.getByRole("heading",{level:1,name:title,exact:true}).waitFor();
async function navigate(page,key,title) {
  if (await page.locator("#menu-open").isVisible()) await act(page,"menu");
  await page.locator('nav a[href="#'+key+'"]').click();
  await show(page,title);
  await ready(page);
  await width(page);
}
async function confirm(page,ack=false) {
  await page.locator("dialog[open]").waitFor();
  if (ack) {
    assert(await page.locator("#dialog-approve").isDisabled());
    await page.locator("#acknowledge").check();
  }
  await width(page);
  await page.locator("#dialog-approve").click();
}
async function exportData(page,action) {
  const download=page.waitForEvent("download");
  if (action==="paired") await pairButton(page,"download").click();
  else await act(page,action);
  let preview;
  if (action==="diagnostics") {
    await page.locator("dialog[open] #dialog-title").getByText("核对本机诊断").waitFor();
    await shot(page,"diagnostics-mobile");
    await page.locator("dialog[open] summary").click();
    preview=JSON.parse(await page.locator("#diagnostic-data").innerText());
    await width(page);
    await confirm(page);
  }
  const item=await download;
  assert.match(item.suggestedFilename(),/^labmoor-(?:task|report|paired|diagnostics)-[a-f0-9]+\.(?:csv|json)$/);
  const chunks=[];
  for await (const chunk of await item.createReadStream()) chunks.push(chunk);
  await item.delete();
  const raw=Buffer.concat(chunks).toString("utf8");
  if (preview) {
    assert.deepEqual(JSON.parse(raw),preview);
    assert.equal(item.suggestedFilename(),"labmoor-diagnostics-"+preview.sha256.slice(0,16)+".json");
  }
  return action==="export-csv"?raw:JSON.parse(raw);
}

async function filterTasks(page,value) {
  await page.locator("#task-state").selectOption(value);
  await ready(page);
  assert.equal(await page.locator("#task-state").inputValue(),value);
  assert(await page.locator('[data-action="previous"]').isDisabled());
  await width(page);
}

async function queueCounts(page,running,ready,waiting,held) {
  for (const [key,count] of Object.entries({running,ready,waiting,held})) {
    assert.equal(await page.locator('[data-queue="'+key+'"]').innerText(),String(count));
  }
  const pending=running+ready+waiting+held;
  assert.equal(await page.locator(".local-load progress").getAttribute("value"),String(pending));
}

async function adjust(page,id,oldRank,oldHold,newRank,newHold) {
  await page.locator('button[data-action="schedule"][data-value="'+id+'"]').click();
  const rank=page.locator("dialog[open] #schedule-priority");
  const hold=page.locator("dialog[open] #schedule-held");
  assert.equal(await rank.inputValue(),String(oldRank));
  assert.equal(await hold.isChecked(),oldHold);
  assert(await page.locator("#dialog-approve").isDisabled());
  await rank.selectOption(String(newRank));
  await hold.setChecked(newHold);
  await confirm(page);
  await page.locator("dialog[open] #dialog-title").getByText("核对单项调度").waitFor();
  assert(await page.locator("#dialog-approve").isDisabled());
  const detail=await page.locator("dialog[open] .facts").innerText();
  assert(detail.includes(id));
  assert(detail.includes(oldRank+" → "+newRank));
  assert(detail.includes((oldHold?"是":"否")+" → "+(newHold?"是":"否")));
}

async function scheduleQueue(page) {
  step("filter by project and state, preserve selections across cursor pages");
  const project=await page.locator("#local-project option").nth(1).getAttribute("value");
  await page.locator("#local-project").selectOption(project);
  await ready(page);
  await queueCounts(page,0,15,0,0);
  await page.locator("#queue-help summary").click();
  assert.match(await page.locator("#queue-help").innerText(),/第 8 次/);
  await filterTasks(page,"CANCELLED");
  assert.equal(await page.locator("[data-job]").count(),1);
  assert.equal(await page.locator('[data-action="schedule"]').count(),0);
  await filterTasks(page,"QUEUED");
  assert.equal(await page.locator('[data-dispatch="PAUSED"]').count(),12);
  await page.locator('[name="compare-local"]').first().check();
  await act(page,"next");
  await ready(page);
  assert.equal(await page.locator('[data-dispatch="PAUSED"]').count(),3);
  await page.locator('[name="compare-local"]').last().check();
  assert.match(await page.locator("#basket").innerText(),/本页外已选 1 项/);
  const key=await page.locator("[data-job]").last().getAttribute("data-job");
  const row=page.locator('[data-job="'+key+'"]');
  let writes=0;
  const count=request=>{
    if (request.url().endsWith("/v1/action") && request.postDataJSON()?.action==="schedule") writes++;
  };
  page.on("request",count);
  step("cancel review without writes, hold one task and change effective priority");
  await adjust(page,key,5,false,9,true);
  await page.locator("#dialog-close").click();
  await ready(page);
  assert.equal(writes,0);
  await page.setViewportSize({width:390,height:844});
  await adjust(page,key,5,false,9,true);
  await shot(page,"schedule-review-mobile");
  await confirm(page,true);
  await ready(page);
  assert.equal(writes,1);
  await queueCounts(page,0,14,0,1);
  await filterTasks(page,"HELD");
  assert.equal(await page.locator("[data-job]").count(),1);
  assert(await row.locator('[name="compare-local"]').isChecked());
  assert.match(await row.innerText(),/单项暂缓/);
  assert.match(await row.innerText(),/调度 9（审批 5）/);
  await page.locator("#queue-help summary").click();
  await shot(page,"held-mobile");
  for (const w of [320,768,930,1024,1440]) {
    await page.setViewportSize({width:w,height:980});
    await width(page);
  }
  await shot(page,"held");
  if (canReopen) {
    step("second local client changes priority while GUI is reviewing stale revision");
    const queued=cli("tasks","--project",project,"--state","QUEUED","--held").items;
    assert.equal(queued.length,1);
    assert.equal(queued[0].id,key);
    assert.equal(queued[0].priority,5);
    assert.equal(queued[0].dispatch.revision,1);
    await adjust(page,key,9,true,9,false);
    const newer=cli("schedule","--task",key,"--revision","1","--priority","8","--hold").task;
    assert.equal(newer.dispatch.revision,2);
    await confirm(page,true);
    await page.locator("dialog[open] code").getByText("SCHEDULE_CONFLICT",{exact:true}).waitFor();
    await shot(page,"schedule-conflict");
    await page.locator("#dialog-close").click();
    await ready(page);
    assert.match(await row.innerText(),/调度 8（审批 5）/);
    assert.equal(writes,2);
    assert.deepEqual(cli("task","--task",key).task,newer);
  }
  step("release from detail while globally paused, keep the approved priority");
  await row.locator(".run-link").click();
  await show(page,"任务详情");
  await ready(page);
  await adjust(page,key,canReopen?8:9,true,7,false);
  await confirm(page,true);
  await ready(page);
  assert.equal(writes,canReopen?3:2);
  page.off("request",count);
  assert.equal(await page.locator('[data-dispatch="PAUSED"]').count(),1);
  assert.match(await page.locator("main").innerText(),/审批 5 · 调度 7/);
  if (canReopen) {
    const released=cli("task","--task",key).task;
    assert.equal(released.priority,5);
    assert.equal(released.dispatch.priority,7);
    assert.equal(released.dispatch.held,false);
    assert.equal(released.dispatch.revision,3);
    assert.equal(released.dispatch.status,"PAUSED");
  }
  await navigate(page,"tasks","任务中心");
  assert.equal(await page.locator("[data-job]").count(),0);
  assert.match(await page.locator("#basket").innerText(),/本页外已选 2 项/);
  await queueCounts(page,0,15,0,0);
  await filterTasks(page,"");
  assert.equal(await page.locator('[name="compare-local"]:checked').count(),1);
  await act(page,"clear-selection");
  await ready(page);
}

async function rejectActiveReport(page) {
  step("reject pending report and checkpoint-free continuation");
  await page.locator('[data-job]:has([title="WAITING"]) [name="compare-local"]').first().check();
  await act(page,"compare-local");
  await show(page,"结果对比");
  await act(page,"report-save");
  await confirm(page);
  await page.locator("dialog[open] code").getByText("REPORT_REQUIRES_TERMINAL",{exact:true}).waitFor();
  await page.locator("#dialog-close").click();
  await ready(page);
  await act(page,"unselect");
  await ready(page);
  await navigate(page,"reports","历史报告");
  assert.equal(await page.locator("[data-report]").count(),0);
  await navigate(page,"tasks","任务中心");
  await page.locator('[data-job]:has([title="CANCELLED"]) .run-link').click();
  await show(page,"任务详情");
  await ready(page);
  assert(await page.locator('[data-action="continue-task"]').isDisabled());
  assert.match(await page.locator(".local-resume").innerText(),/没有可用的已完成轮次/);
  await navigate(page,"tasks","任务中心");
}

async function saveArchive(page,action) {
  await act(page,action);
  await confirm(page);
  await show(page,"报告详情");
  await ready(page);
  await width(page);
  const route=new URL(page.url()).hash;
  assert.match(route,/^#report\/[0-9a-f]{32}$/);
  return route.slice("#report/".length);
}

async function verifyExport(page,id,summary,trace) {
  await act(page,"report-export");
  await confirm(page);
  const dialog=page.locator("dialog[open]");
  const directory=await dialog.locator(".local-report-path").innerText();
  assert.match(directory,/^reports\/[a-f0-9]{64}$/);
  const hashes=await dialog.locator(".local-file-hash").allInnerTexts();
  assert.equal(hashes.length,2);
  assert.equal(hashes[0],directory.slice(8));
  await width(page);
  if (managed) {
    const root=realpathSync(home);
    const files=["report.json","measurements.csv"].map((file,i)=>{
      const path=realpathSync(join(root,directory,file));
      assert(path.startsWith(root+sep));
      const bytes=readFileSync(path);
      assert.equal(createHash("sha256").update(bytes).digest("hex"),hashes[i]);
      return bytes.toString("utf8");
    });
    const doc=JSON.parse(files[0]);
    assert.equal(doc.id,id);
    assert.equal(doc.format,"local-report-1");
    assert.deepEqual(doc.comparison,summary.report);
    assert.deepEqual(doc.inputs.history[trace.task.id],trace.points);
    assert.equal(doc.csv.sha256,hashes[1]);
    assert.equal(doc.csv.rows,11*55);
    assert.equal(files[1].trim().split("\r\n").length,doc.csv.rows+1);
  }
  await page.locator("#dialog-close").click();
  await ready(page);
  return hashes;
}

async function pairShot(page,name) {
  if (!shots) return;
  await page.waitForFunction(()=>getComputedStyle(document.getElementById("notice")).opacity==="0");
  await page.locator("#local-paired").screenshot({path:join(shots,"local-paired-"+name+".png")});
}

async function selectPair(page,epochs,baseline,candidate) {
  for (const [field,value] of Object.entries({epochs,baseline,candidate})) {
    const select=page.locator("#pair-"+field);
    if (await select.inputValue()!==String(value)) await select.selectOption(String(value));
  }
  assert(await pairButton(page,"read").isEnabled());
}

async function readPair(page,id,epochs,a,b) {
  const pending=page.waitForRequest(req=>req.url().endsWith("/v1/action") &&
    req.postDataJSON()?.action==="report-paired");
  await pairButton(page,"read").click();
  assert.deepEqual((await pending).postDataJSON(),{action:"report-paired",
    args:{report:id,epochs,baseline:a,candidate:b}});
  await ready(page);
  await width(page);
  const data=await exportData(page,"paired");
  assert.equal(data.format,"local-paired-1");
  assert.equal(data.report,id);
  assert.equal(data.direction,"candidate_minus_baseline");
  assert.equal(data.epochs,epochs);
  assert.equal(data.baseline,a);
  assert.equal(data.candidate,b);
  assert.equal(await page.locator("[data-pair-seed]").count(),data.n);
  assert.equal(await page.locator("[data-excluded]").count(),data.missing);
  assert.equal(await page.locator(".paired-other li").count(),data.ignored.length);
  assert.equal(await page.locator('.paired-proof [title="'+data.report_sha256+'"]').count(),1);
  assert.equal(await page.locator('.paired-proof [title="'+data.evidence+'"]').count(),1);
  if (canReopen) {
    const compared=cli("report-paired","--report",id,"--epochs",String(epochs),
      "--baseline",String(a),"--candidate",String(b)).paired;
    assert.deepEqual(data,compared);
  }
  return data;
}

async function pairedHistory(page,id,report) {
  step("verify paired seed deltas, signed percentage points and archive-only curves");
  const original=canReopen?cli("report","--report",id):null;
  const a=report.groups.find(g=>g.missing===0).rate;
  const b=report.groups.find(g=>g.missing===1).rate;
  await selectPair(page,55,a,b);
  const result=await readPair(page,id,55,a,b);
  assert.equal(result.total,3);
  assert.equal(result.n,2);
  assert.equal(result.ignored.length,6);
  assert.equal(result.excluded.length,1);
  assert.equal(result.excluded[0].candidate.reason,"CANCELLED");
  assert.equal(result.excluded[0].baseline.reason,null);
  assert.match(await page.locator(".paired-omissions").innerText(),/候选 · 已取消/);
  assert.equal(await page.locator(".paired-means tbody tr").count(),5);
  for (const key of ["loss","val_loss","accuracy","f1","uar"]) {
    const values=result.pairs.map(p=>p.candidate.point[key]-p.baseline.point[key]);
    assert.deepEqual(result.pairs.map(p=>p.delta[key]),values);
    const average=(values[0]+values[1])/2;
    assert(Math.abs(result.metrics[key].mean-average)<1e-12);
    assert(Math.abs(result.metrics[key].stdev-Math.abs(values[0]-values[1])/Math.SQRT2)<1e-12);
    const multiplier=["accuracy","f1","uar"].includes(key)?100:1;
    const shown=await page.locator('.paired-means [data-metric="'+key+'"] td').first().innerText();
    assert(Math.abs(Number(shown)-average*multiplier)<0.0000051);
    assert.equal(shown.startsWith("+"),average>0);
    const side=page.locator('.paired-seed[open] [data-metric="'+key+'"] td');
    assert.equal(Number(await side.nth(0).getAttribute("title")),result.pairs[0].baseline.point[key]);
    assert.equal(Number(await side.nth(1).getAttribute("title")),result.pairs[0].candidate.point[key]);
  }
  if (original) {
    assert.equal(result.report_sha256,original.report.sha256);
    assert.equal(result.input_sha256,original.report.input_sha256);
    for (const pair of result.pairs) for (const side of [pair.baseline,pair.candidate]) {
      assert.deepEqual(side.point,original.tasks.find(t=>t.id===side.task).metrics);
    }
  }
  await page.locator(".paired-other summary").click();
  await page.locator(".paired-proof summary").click();
  await pairShot(page,"desktop");
  await page.setViewportSize({width:390,height:844});
  await width(page);
  for (const table of await page.locator("#local-paired .table-wrap:visible").all()) {
    assert(await table.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  }
  await pairShot(page,"mobile");
  const side=result.pairs[0].candidate;
  await page.locator('.paired-seed[open] a[href="#report/'+id+'/'+side.task+'"]').click();
  await show(page,"报告曲线");
  await ready(page);
  assert.equal(await page.locator(".sample-table tbody tr").count(),55);
  await page.locator('.page-heading a[href="#report/'+id+'"]').click();
  await show(page,"报告详情");
  await ready(page);
  assert.equal(await page.locator("[data-pair-seed]").count(),2);
  await pairButton(page,"swap").click();
  await ready(page);
  assert.equal(await pairButton(page,"download").count(),0);
  const reversed=await readPair(page,id,55,b,a);
  assert.notEqual(result.evidence,reversed.evidence);
  for (const [k,v] of Object.entries(result.metrics)) {
    assert.equal(reversed.metrics[k].mean+v.mean,0);
    assert.equal(reversed.metrics[k].stdev,v.stdev);
  }
  await page.locator("#pair-baseline").selectOption(String(a));
  assert(await pairButton(page,"read").isDisabled());
  assert.equal(await pairButton(page,"download").count(),0);
  assert.equal(await page.locator(".paired-output").count(),0);
  for (const widthPx of [320,390,768,1024,1440]) {
    await page.setViewportSize({width:widthPx,height:980});
    await width(page);
  }
  if (original) assert.deepEqual(cli("report","--report",id),original);
}

async function history(page,summary,trace) {
  step("save immutable comparison, check partial statistics and export bytes");
  const id=await saveArchive(page,"report-save");
  const original=trace.task.id;
  assert.equal(await page.locator("[data-record]").count(),12);
  assert.equal(await page.locator('[data-record] a[href^="#report/"]').count(),11);
  assert.match(await page.locator("main > .panel").first().innerText(),/11 项计入，1 项缺失/);
  await page.locator(".local-definitions summary").click();
  assert.equal(await page.locator(".local-terms > div").count(),8);
  await page.locator(".local-definitions summary").click();
  await shot(page,"archive");
  const hashes=await verifyExport(page,id,summary,trace);
  if (schema>=8004) await pairedHistory(page,id,summary.report);
  else assert.equal(await page.locator("#local-paired").count(),0);
  await page.setViewportSize({width:390,height:844});
  await width(page);
  assert.deepEqual(await verifyExport(page,id,summary,trace),hashes);
  const record=page.locator('[data-record="'+original+'"]');
  await record.locator("summary").click();
  assert.equal(await record.locator('.hash[title="'+trace.checkpoint+'"]').count(),1);
  await width(page);
  await record.locator('a[href^="#report/"]').click();
  await show(page,"报告曲线");
  await ready(page);
  await width(page);
  assert.equal(await page.locator(".sample-table tbody tr").count(),55);
  assert.equal(await page.locator(".sample-table tbody tr:last-child td").nth(1).innerText(),
    String(trace.points.at(-1).val_loss));
  assert.equal(await page.locator('[data-action="export-trace"]').count(),0);
  await page.locator(".chart-grid [data-sample][tabindex='0']").first().focus();
  await page.keyboard.press("Enter");
  await page.locator("dialog[open] #dialog-title").getByText(/第 55 轮/).waitFor();
  await page.locator("#dialog-close").click();
  await shot(page,"archive-curve-mobile");
  await navigate(page,"compare","结果对比");
  assert.equal(await saveArchive(page,"report-save"),id);
  await navigate(page,"reports","历史报告");
  assert.equal(await page.locator("[data-report]").count(),1);
  await shot(page,"archive-mobile");
  return id;
}

async function continueStudy(page,original,reportId) {
  step("open archived evidence and prepare checkpoint continuation");
  await navigate(page,"reports","历史报告");
  const selected=await page.locator("#local-project option").nth(1).getAttribute("value");
  await page.locator("#local-project").selectOption(selected);
  await ready(page);
  await page.locator('[data-report="'+reportId+'"] a').click();
  await show(page,"报告详情");
  await page.locator('[data-record="'+original.task.id+'"] a[href^="#task/"]').click();
  await show(page,"任务详情");
  await ready(page);
  await page.setViewportSize({width:390,height:844});
  await act(page,"continue-task");
  const target=page.locator("#continue-epochs");
  await target.fill("55");
  await page.locator("#dialog-approve").click();
  assert(await target.evaluate(field=>field.validity.rangeUnderflow));
  await target.fill("201");
  assert(await target.evaluate(field=>field.validity.rangeOverflow));
  await target.fill("200");
  await page.locator("#continue-priority").fill("8");
  assert.match(await page.locator("#continue-total").innerText(),/新增 145 轮/);
  await width(page);
  await shot(page,"continue-mobile");
  await confirm(page);
  await show(page,"草稿与审批");
  await ready(page);
  const plan=page.locator(".local-plans > li").first();
  assert.match(await plan.innerText(),/续训 · 第 56–200 轮 · 优先级 8/);
  await plan.locator('[data-action="inspect-plan"]').click();
  const digest=await page.locator("dialog .confirm-digest").innerText();
  assert.match(digest,/^[0-9a-f]{64}$/);
  assert.match(await page.locator("dialog").innerText(),/仅操作员/);
  for (const key of [original.task.id,original.task.run,original.task.attempt,original.checkpoint]) {
    assert.equal(await page.locator('dialog .local-lineage .hash[title="'+key+'"]').count(),1);
  }
  await width(page);
  await confirm(page,true);
  await ready(page);
  await page.getByRole("button",{name:"核对并入队",exact:true}).click();
  assert.equal(await page.locator("dialog .confirm-digest").innerText(),digest);
  await confirm(page,true);
  await show(page,"任务中心");
  await ready(page);
  await width(page);
  const child=await page.locator("[data-job]").first().getAttribute("data-job");
  assert.notEqual(child,original.task.id);
  await page.locator('[data-job="'+child+'"] .run-link').click();
  await show(page,"任务详情");
  await ready(page);
  assert.match(await page.locator(".local-progress").innerText(),/0 \/ 200 轮/);
  assert.equal(await page.locator(".chart-grid").count(),0);
  assert(await page.locator('[data-action="continue-task"]').isDisabled());
  await width(page);
  step("start approved child, verify inherited prefix and independent task");
  await page.setViewportSize({width:1440,height:980});
  await navigate(page,"settings","服务与诊断");
  await act(page,"resume");
  await confirm(page);
  await ready(page);
  await navigate(page,"tasks","任务中心");
  await page.locator('[data-job="'+child+'"] .run-link').click();
  await show(page,"任务详情");
  await ready(page);
  await act(page,"follow");
  await page.locator(".sample-table tbody tr").nth(199).waitFor({timeout:65000});
  await page.locator(".local-resume").getByText(/已完成 200 轮/).waitFor({timeout:30000});
  await ready(page);
  assert(await page.locator('[data-action="continue-task"]').isDisabled());
  assert.equal(await page.locator(".sample-table tbody .local-inherited").count(),55);
  const continued=await exportData(page,"export-trace");
  assert.equal(continued.task.state,"SUCCEEDED");
  assert.equal(continued.task.id,child);
  assert.notEqual(continued.task.run,original.task.run);
  assert.notEqual(continued.task.attempt,original.task.attempt);
  assert.equal(continued.task.continuation.task,original.task.id);
  assert.equal(continued.task.continuation.checkpoint,original.checkpoint);
  assert.deepEqual(continued.points.slice(0,55),original.points);
  assert.equal(continued.points.length,200);
  const id=await saveArchive(page,"save-task");
  assert.notEqual(id,reportId);
  if (schema>=8004) {
    assert.match(await page.locator("#local-paired").innerText(),/没有同一轮数下的两档学习率/);
    assert.equal(await pairButton(page,"read").count(),0);
  }
  await page.locator('[data-record="'+child+'"] a[href^="#report/"]').click();
  await show(page,"报告曲线");
  await ready(page);
  assert.equal(await page.locator(".sample-table tbody tr").count(),200);
  assert.equal(await page.locator(".sample-table tbody .local-inherited").count(),55);
  await page.locator(".local-proof summary").click();
  await page.setViewportSize({width:390,height:844});
  await width(page);
  await shot(page,"lineage-mobile");
  await page.locator(".local-lineage a").click();
  await show(page,"任务详情");
  await ready(page);
  const source=await exportData(page,"export-trace");
  assert.deepEqual(source.task,original.task);
  assert.deepEqual(source.points,original.points);
  assert.equal(source.checkpoint,original.checkpoint);
}

async function prepareDependency(page) {
  step("pause and hold a prerequisite before restarting the same controller");
  assert.equal(cli("pause").mode,"PAUSED");
  const project=cli("register","--name","单项调度与前置任务").project.id;
  const enqueue=(seed,after)=>{
    const p=cli("draft","--project",project,"--seeds",String(seed),"--rates","50",
      "--epochs","15","--priority","4",...(after?["--after",after]:[])).plan;
    const consent=["--plan",p.id,"--digest",p.digest];
    cli("approve",...consent);
    return cli("enqueue",...consent).tasks[0].id;
  };
  const parent=enqueue(81);
  const child=enqueue(82,parent);
  const other=enqueue(83);
  await navigate(page,"tasks","任务中心");
  await page.locator("#local-project").selectOption(project);
  await ready(page);
  await filterTasks(page,"QUEUED");
  await queueCounts(page,0,2,1,0);
  await adjust(page,parent,4,false,0,true);
  await confirm(page,true);
  await ready(page);
  await queueCounts(page,0,1,1,1);
  await shot(page,"dependency");
  return {project,parent,child,other,prior:cli("task","--task",parent).task};
}

async function lastAdjustment(page,key) {
  // Amortize Python startup only. Every command still uses the public CLI,
  // its own request key and a real transaction on the disposable controller.
  step("exercise the final release after 127 audited scheduling changes");
  assert(managed);
  const program=`
import sys
if sys.argv[1]:
    sys.path.insert(0, sys.argv[1])
from labmoor.cli import main
for revision in range(1, 127):
    rc = main(["controller", "--home", sys.argv[2], "schedule", "--task", sys.argv[3],
               "--revision", str(revision), "--priority", str(revision % 2), "--hold"])
    if rc:
        sys.exit(rc)
`;
  execFileSync(python,["-I","-B","-c",program,source?resolve("src"):"",home,key],{
    windowsHide:true,timeout:90000,stdio:"ignore"
  });
  assert.equal(cli("task","--task",key).task.dispatch.revision,127);
  await act(page,"reload");
  await ready(page);
  const button=page.locator('button[data-action="schedule"][data-value="'+key+'"]');
  await button.click();
  assert.match(await page.locator("dialog[open]").innerText(),/最后一次调整必须解除暂缓/);
  assert(await page.locator("#schedule-held").isChecked());
  await page.locator("#schedule-priority").selectOption("1");
  assert(await page.locator("#dialog-approve").isDisabled());
  await width(page);
  await shot(page,"last-adjustment-mobile");
  await page.locator("#dialog-close").click();
  await ready(page);
  await adjust(page,key,0,true,0,false);
  assert.match(await page.locator("dialog[open]").innerText(),/调度只读/);
  await confirm(page,true);
  await ready(page);
  assert.equal(await button.innerText(),"调度只读");
  assert(await button.isDisabled());
}

async function verifyDependency(page,{project,parent,child,other,prior}) {
  step("drain independent work, preserve held task and its successor across restart");
  assert.equal(cli("status").mode,"PAUSED");
  assert.deepEqual(cli("task","--task",parent).task,prior);
  await navigate(page,"home","总览");
  assert.match(await page.locator(".local-overview").innerText(),/1 项单独暂缓/);
  await act(page,"resume");
  await confirm(page);
  await ready(page);
  await act(page,"drain");
  assert.match(await page.locator("dialog[open]").innerText(),/目前暂缓 1 项，等待前置任务 1 项/);
  await confirm(page);
  await ready(page);
  const until=Date.now()+40000;
  while (Date.now()<until && cli("status").mode==="DRAINING") {
    await new Promise(resolve=>setTimeout(resolve,250));
  }
  assert.equal(cli("status").mode,"PAUSED");
  assert.equal(cli("task","--task",other).task.state,"SUCCEEDED");
  await navigate(page,"tasks","任务中心");
  await page.locator("#local-project").selectOption(project);
  await ready(page);
  await filterTasks(page,"QUEUED");
  await queueCounts(page,0,0,1,1);
  assert.equal(await page.locator("[data-job]").count(),2);
  assert.equal(await page.locator('[data-job="'+child+'"] [data-dispatch="DEPENDENCY"]').count(),1);
  assert.equal(await page.locator('[data-job="'+parent+'"] [data-dispatch="HELD"]').count(),1);
  await page.setViewportSize({width:390,height:844});
  await width(page);
  await shot(page,"drained-mobile");
  await lastAdjustment(page,parent);
  await queueCounts(page,0,1,1,0);
  assert.equal(await page.locator('[data-job="'+parent+'"] [data-dispatch="PAUSED"]').count(),1);
  step("explicitly resume service and verify approved parameters after execution");
  await navigate(page,"home","总览");
  await act(page,"resume");
  await confirm(page);
  await ready(page);
  await navigate(page,"tasks","任务中心");
  await page.locator("#local-project").selectOption(project);
  await ready(page);
  await filterTasks(page,"");
  await act(page,"follow");
  await page.locator('[data-job="'+child+'"] [title="SUCCEEDED"]').waitFor({timeout:45000});
  await ready(page);
  await act(page,"reload");
  await ready(page);
  await queueCounts(page,0,0,0,0);
  assert.equal(await page.locator('[data-action="schedule"]').count(),0);
  assert.equal(await page.locator('[data-job] [title="SUCCEEDED"]').count(),3);
  await page.locator('[data-job="'+parent+'"] .run-link').click();
  await show(page,"任务详情");
  await ready(page);
  assert.match(await page.locator("main").innerText(),/审批 4 · 调度 0/);
  const trace=await exportData(page,"export-trace");
  assert.equal(trace.task.priority,4);
  assert.equal(trace.task.plan,prior.plan);
  assert.equal(trace.task.run,prior.run);
  assert.equal(trace.task.attempt,prior.attempt);
  assert.equal(trace.task.dispatch.priority,0);
  assert.equal(trace.task.dispatch.revision,128);
  assert.equal(trace.task.dispatch.status,"TERMINAL");
  await act(page,"continue-task");
  assert.equal(await page.locator("#continue-priority").inputValue(),"4");
  await page.locator("#dialog-close").click();
  await ready(page);
  await act(page,"clone-task");
  await show(page,"新建实验");
  assert.equal(await page.locator('#local-grid [name="priority"]').inputValue(),"4");
}

async function restartAndPage(page,reportId,summary) {
  step("page through CLI and browser archives after a service restart");
  for (const t of summary.tasks.slice(0,11)) cli("report-save","--tasks",t.id);
  const dependency=schema>=8003?await prepareDependency(page):null;
  const before=cli("status");
  await page.close();
  assert.equal(cli("stop").service,"STOPPED");
  const restarted=cli("start");
  assert.equal(restarted.service,"ONLINE");
  assert.notEqual(restarted.instance,before.instance);
  assert.equal(restarted.controller,before.controller);
  page=await paired(launcher());
  await navigate(page,"reports","历史报告");
  assert.equal(await page.locator("[data-report]").count(),12);
  await act(page,"next");
  await ready(page);
  assert.equal(await page.locator("[data-report]").count(),1);
  assert(await page.locator('[data-action="next"]').isDisabled());
  await page.locator('[data-report="'+reportId+'"] a').click();
  await show(page,"报告详情");
  await ready(page);
  assert.equal(await page.locator("[data-record]").count(),12);
  if (dependency) await verifyDependency(page,dependency);
  if (schema>=8004) await pairedCases(page,reportId);
  return page;
}

async function openReport(page,id,project) {
  await navigate(page,"reports","历史报告");
  await page.locator("#local-project").selectOption(project);
  await ready(page);
  await page.locator('[data-report="'+id+'"] a').click();
  await show(page,"报告详情");
  await ready(page);
}

async function pairedCases(page,reportId) {
  step("create archived single, unmatched and continuation cases with two epoch targets");
  const {tasks,report}=cli("report","--report",reportId);
  const {project}=report;
  const original=tasks.filter(t=>t.state==="SUCCEEDED");
  const a=original[0];
  const b=original.find(t=>t.seed===a.seed && t.rate!==a.rate);
  const c=original.find(t=>t.seed!==a.seed && t.rate!==a.rate && t.rate!==b.rate);
  const resumed=cli("tasks","--project",project,"--state","SUCCEEDED","--limit","50").items.find(t=>t.continuation);
  const rate=resumed.rate===100?50:100;
  const p=cli("draft","--project",project,"--seeds",String(resumed.seed),"--rates",String(rate),"--epochs","200").plan;
  const consent=["--plan",p.id,"--digest",p.digest];
  cli("approve",...consent);
  const fresh=completed(cli,cli("enqueue",...consent).tasks[0].id);
  const {id}=cli("report-save","--tasks",a.id,b.id,c.id,resumed.id,fresh.task.id).report;
  const cursor=cli("events","--latest").next;
  await openReport(page,id,project);
  assert.equal(await page.locator("#pair-epochs option").count(),2);
  await selectPair(page,55,a.rate,b.rate);
  const one=await readPair(page,id,55,a.rate,b.rate);
  assert.equal(one.n,1);
  assert.deepEqual(one.warnings,["SINGLE_SEED"]);
  assert.deepEqual(await page.locator(".paired-means tbody td:last-child").allInnerTexts(),Array(5).fill("—"));
  await pairShot(page,"single-mobile");
  await selectPair(page,55,a.rate,c.rate);
  const none=await readPair(page,id,55,a.rate,c.rate);
  assert.equal(none.n,0);
  assert.equal(none.missing,2);
  assert.equal(none.ignored.length,3);
  assert.deepEqual(none.warnings,["INCOMPLETE","NO_PAIRS"]);
  assert.equal(await page.locator(".paired-means").count(),0);
  assert.equal(await page.locator(".paired-omissions").getByText(/报告中无此项/).count(),2);
  await pairShot(page,"unmatched-mobile");
  await selectPair(page,200,resumed.rate,rate);
  const mixed=await readPair(page,id,200,resumed.rate,rate);
  assert.equal(mixed.n,0);
  assert.equal(mixed.total,1);
  assert.equal(mixed.excluded[0].baseline.reason,"CONTINUATION");
  assert.equal(mixed.excluded[0].candidate.reason,null);
  assert.match(await page.locator(".paired-omissions").innerText(),/基线 · 从检查点续训/);
  assert.equal(cli("events","--latest").next,cursor);
  await pairShot(page,"continuation-mobile");
}

async function restoredController() {
  step("exercise installed schema "+oldSchema+" CPU runner in a new isolated root");
  const prior=join(container,"旧根");
  const bundle=join(container,"旧账本.lmb");
  const old=(...args)=>command(previous,false,prior,...args);
  assert.equal(old("init").schema,oldSchema);
  const service=old("start");
  let approved,draft,finished,waiting,history,peer;
  try {
    assert.equal(service.version,"0.1.0."+restores[0]);
    const project=old("register","--name","迁移复核").project.id;
    const prepare=seed=>old("draft","--project",project,"--seeds",String(seed),"--rates","50",
      ...(seed===17 && schema>=8004?["100"]:[]),"--epochs","55").plan;
    const approve=p=>old("approve","--plan",p.id,"--digest",p.digest).plan;
    const enqueue=p=>old("enqueue","--plan",p.id,"--digest",p.digest).tasks;
    const trials=enqueue(approve(prepare(17)));
    finished=completed(old,trials[0].id);
    if (schema>=8004) peer=completed(old,trials[1].id);
    if (verifiable) {
      const saved=old("report-save","--tasks",...trials.map(t=>t.id)).report;
      history=old("report","--report",saved.id);
      assert.equal(history.report.rows,55*trials.length);
    }
    assert.equal(old("pause").mode,"PAUSED");
    waiting=enqueue(approve(prepare(18)))[0];
    assert.equal(waiting.state,"QUEUED");
    if (oldSchema>=8003) {
      const hold=old("schedule","--task",waiting.id,"--revision","0","--priority","9","--hold");
      assert.equal(hold.task.dispatch.held,true);
    }
    approved=approve(prepare(19));
    draft=prepare(20);
    old("grant","--project",project,"--role","execute","--seconds","600");
  } finally {
    assert.equal(old("stop").service,"STOPPED");
  }
  step("offline backup and dry-run before restoring into a different root");
  const backup=command(python,source,prior,"backup","--output",bundle);
  assert.equal(backup.schema,oldSchema);
  const pin=createHash("sha256").update(readFileSync(bundle)).digest("hex");
  assert.equal(backup.sha256,pin);
  const args=["--file",bundle,"--sha256",pin];
  assert(cli("verify-backup",...args).verified);
  assert(cli("restore",...args,"--dry-run").dry_run);
  assert(!existsSync(home));
  const restored=cli("restore",...args);
  assert.equal(restored.schema,schema);
  assert.equal(restored.mode,"PAUSED");
  assert.equal(restored.reset_approvals,1);
  assert.equal(restored.revoked,1);
  assert.equal(restored.blocked,1);
  assert.notEqual(restored.controller,service.controller);
  const info=cli("start");
  started=true;
  console.log("Restored version %s · build %s",info.version,info.build);
  assert.notEqual(info.build,service.build);
  assert.notEqual(info.version,service.version);
  assert.equal(info.mode,"PAUSED");
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM});
  const page=await paired(launcher());
  step("old approvals reset, historical tasks retain original evidence");
  await navigate(page,"plans","草稿与审批");
  for (const p of [approved,draft]) {
    const inspect=page.locator('[data-action="inspect-plan"][data-value="'+p.id+'"]');
    assert.equal(await inspect.innerText(),verifiable?"审阅计划":"查看原因");
    await inspect.click();
    assert.equal(await page.locator("dialog .confirm-digest").innerText(),p.digest);
    if (verifiable) {
      assert.equal(await page.locator("#dialog-approve").innerText(),"批准一次");
      assert(await page.locator("#dialog-approve").isDisabled());
    } else {
      assert.equal(await page.locator("#dialog-approve").count(),0);
      assert.match(await page.locator("dialog").innerText(),/复制参数重建/);
    }
    await page.locator("#dialog-close").click();
    await ready(page);
  }
  await shot(page,"restored-plans");
  await page.setViewportSize({width:390,height:844});
  await navigate(page,"tasks","任务中心");
  if (schema>=8003) {
    await queueCounts(page,0,0,0,0);
    assert.equal(await page.locator('[data-action="schedule"]').count(),0);
    await filterTasks(page,"BLOCKED");
    assert.equal(await page.locator("[data-job]").count(),1);
    await filterTasks(page,"");
  }
  assert.match(await page.locator('[data-job="'+waiting.id+'"]').innerText(),/恢复后需要重新审阅/);
  await page.locator('[data-job="'+finished.task.id+'"] .run-link').click();
  await show(page,"任务详情");
  await ready(page);
  assert.equal(await page.locator('[data-action="continue-task"]').isEnabled(),verifiable);
  if (!verifiable) assert.match(await page.locator(".local-resume").innerText(),/复制参数/);
  const trace=await exportData(page,"export-trace");
  assert.equal(trace.continuation_reason,verifiable?null:"RUNTIME_UNVERIFIED");
  assert.equal(trace.checkpoint,finished.checkpoint);
  assert.equal(trace.points.length,55);
  assert.deepEqual(trace.points.slice(0,finished.points.length),finished.points);
  await width(page);
  await shot(page,"restored-task-mobile");
  if (verifiable) {
    step("reopen exact archived "+restores[0]+" report on the new controller");
    assert.deepEqual(cli("report","--report",history.report.id),history);
    await navigate(page,"reports","历史报告");
    assert.equal(await page.locator("[data-report]").count(),1);
    await page.locator('[data-report="'+history.report.id+'"] a').click();
    await show(page,"报告详情");
    await ready(page);
    assert.equal(await page.locator('[data-record="'+finished.task.id+'"]').count(),1);
    assert.doesNotMatch(await page.locator(".local-warnings").innerText(),/部分旧记录/);
  } else {
    await saveArchive(page,"save-task");
    assert.match(await page.locator(".local-warnings").innerText(),/部分旧记录/);
  }
  await shot(page,"restored-report-mobile");
  assert.equal(await page.locator("#share-report").count(),schema>=8006?1:0);
  if (schema>=8006 && verifiable) {
    const before=cli("events","--latest").next;
    await page.locator("#share-report [type=submit]").click();
    await page.locator("dialog[open] .confirm-digest").waitFor();
    assert.equal(await page.locator("dialog .confirm-digest").textContent(),history.report.sha256);
    assert(await page.locator("#dialog-approve").isDisabled());
    await page.locator("#dialog-close").click();
    await ready(page);
    assert.equal(cli("events","--latest").next,before);
  }
  if (peer) {
    step("compare two historical rates without adding or replacing runtime evidence");
    if (!verifiable) {
      const saved=cli("report-save","--tasks",trace.task.id,peer.task.id).report;
      history=cli("report","--report",saved.id);
      await openReport(page,saved.id,saved.project);
    }
    await selectPair(page,55,50,100);
    const data=await readPair(page,history.report.id,55,50,100);
    assert.equal(data.total,1);
    assert.equal(data.n,verifiable?1:0);
    if (verifiable) {
      assert.match(data.runtime,/^[a-f0-9]{64}$/);
      assert.equal(data.metrics.accuracy.stdev,null);
    } else {
      assert.equal(data.runtime,null);
      assert.equal(data.excluded[0].baseline.reason,"RUNTIME_UNVERIFIED");
      assert.equal(data.excluded[0].candidate.reason,"RUNTIME_UNVERIFIED");
      assert.match(await page.locator(".paired-omissions").innerText(),/运行环境未核验/);
    }
    if (oldSchema>=8003) {
      const current=cli("task","--task",waiting.id).task;
      assert.equal(current.dispatch.revision,1);
      assert.equal(current.dispatch.status,"TERMINAL");
      assert.equal(current.dispatch.held,false);
    }
    assert.deepEqual(cli("report","--report",history.report.id),history);
    await pairShot(page,"restored-"+restores[0]+"-mobile");
  }
  step("copy parameters into a new ordinary draft and review without enqueuing");
  await navigate(page,"plans","草稿与审批");
  await page.locator('[data-action="clone"][data-value="'+draft.id+'"]').click();
  await show(page,"新建实验");
  assert.equal(await page.locator('#local-grid [name="seeds"]').inputValue(),"20");
  assert.equal(await page.locator('#local-grid [name="epochs"]').inputValue(),"55");
  await page.locator("#local-grid [type=submit]").click();
  await show(page,"草稿与审批");
  await ready(page);
  await act(page,"inspect-plan");
  assert.notEqual(await page.locator("dialog .confirm-digest").innerText(),draft.digest);
  assert.equal(await page.locator(".local-lineage").count(),0);
  await confirm(page,true);
  await ready(page);
  const current=cli("plans").items;
  assert.equal(current.filter(p=>p.state==="APPROVED").length,1);
  assert.equal(current[0].review_blocker,null);
  assert.match(current[0].runtime,/^[a-f0-9]{64}$/);
  const priorPlan=current.find(p=>p.id===approved.id);
  assert.equal(priorPlan.review_blocker,verifiable?null:"RUNTIME_UNVERIFIED");
  assert.equal(priorPlan.state,"DRAFT");
  assert.equal(cli("tasks").items.length,peer?3:2);
  assert(cli("grants").grants.every(g=>g.revoked));
  assert.equal(cli("status").mode,"PAUSED");
  assert.equal(old("status").service,"STOPPED");
  await page.close();
  stopped=cli("stop").service==="STOPPED";
  assert(stopped);
  assert.deepEqual(errors,[]);
  console.log("Chromium %s · verified restored %d history, %d review guards and fresh approval.",
    browser.version(),oldSchema,schema);
}
async function run() {
  let path;
  if (managed) {
    step(source?"new checkout root":"new installed root");
    assert.equal(cli("init").target,"local-cpu");
    const info=cli("start");
    started=true;
    assert.equal(info.service,"ONLINE");
    assert.equal(info.target,"local-cpu");
    if (releases.length) assert.equal(info.version,"0.1.0."+releases[0]);
    console.log("Version %s · build %s",info.version,info.build);
    path=launcher();
  } else {
    path=resolve(entryArg);
    if (home) assert(realpathSync(path).startsWith(realpathSync(home)+sep));
  }
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM});
  console.log("Chromium %s",browser.version());
  step("pair and check clean controller");
  let page=await paired(path);
  assert.equal(await page.locator('nav a[href="#reports"]').count(),legacy?0:1);
  assert.equal(await page.locator('nav a[href="#measurements"]').count(),schema>=8005?1:0);
  assert.equal(await page.locator(".local-start").count(),1);
  await shot(page,"start");
  step("pause scheduling, register synthetic project");
  await act(page,"pause");
  await confirm(page);
  await ready(page);
  assert(await page.locator('button[data-action="resume"]').isVisible());
  await navigate(page,"projects","项目登记");
  await page.locator('[name="name"]').fill("<unsafe>");
  await page.locator("#registration [type=submit]").click();
  await page.locator("dialog[open] code").getByText("INVALID_NAME",{exact:true}).waitFor();
  await page.locator("#dialog-close").click();
  assert.equal(await page.locator("unsafe").count(),0);
  await page.locator('[name="name"]').fill("分类对照 01");
  await page.locator("#registration [type=submit]").click();
  await show(page,"新建实验");
  await ready(page);
  step("reject invalid grid, preserve edits");
  const grid=page.locator("#local-grid");
  await grid.locator('[name="seeds"]').fill("7,7");
  await grid.locator('[type="submit"]').click();
  await page.locator("dialog[open] code").getByText("INVALID_GRID",{exact:true}).waitFor();
  await page.locator("#dialog-close").click();
  assert.equal(await grid.locator('[name="seeds"]').inputValue(),"7,7");
  step("prepare grid and verify digest review");
  await grid.locator('[name="seeds"]').fill("7, 11, 13, 17");
  await grid.locator('[name="rates"]').fill("0.025, 0.05, 0.075, 0.1");
  await grid.locator('[name="epochs"]').fill("55");
  assert.equal(await page.locator(".local-total strong").innerText(),"16");
  await shot(page,"grid");
  await grid.locator('[type="submit"]').click();
  await show(page,"草稿与审批");
  await ready(page);
  await act(page,"inspect-plan");
  const digest=await page.locator("dialog .confirm-digest").innerText();
  assert.match(digest,/^[0-9a-f]{64}$/);
  assert.equal(await page.locator("dialog tbody tr").count(),16);
  await shot(page,"review");
  await page.locator("dialog summary").click();
  assert.equal(await page.locator("dialog tbody tr:visible").count(),16);
  await confirm(page,true);
  await ready(page);
  assert.equal(await page.locator(".local-plans > li").count(),1);
  await page.getByRole("button",{name:"核对并入队",exact:true}).click();
  assert.equal(await page.locator("dialog .confirm-digest").innerText(),digest);
  step("drop enqueue response after real controller accepted it");
  let sent=0;
  const lostReceipt=async route=>{
    if (route.request().postDataJSON()?.action!=="enqueue") return route.continue();
    const reply=await route.fetch();
    if (reply.ok()) sent++;
    await route.abort();
  };
  await page.route("**/v1/action",lostReceipt);
  await confirm(page,true);
  await page.locator("#local-warning").getByText(/写入结果待核对/).waitFor();
  await page.unroute("**/v1/action",lostReceipt);
  assert.equal(sent,1);
  assert(await page.locator("[data-action=inspect-plan]").isDisabled());
  await act(page,"reload");
  await ready(page);
  const consumed=schema>=8007?"[data-review-status=CONSUMED]":"[title=SUCCEEDED]";
  assert.equal(await page.locator(".local-plans "+consumed).count(),1);
  if (schema>=8007) assert.equal(await page.locator(".local-plans "+consumed).innerText(),"已入队");
  await navigate(page,"tasks","任务中心");
  assert.equal(await page.locator("[data-job]").count(),12);
  assert.equal(await page.locator('[data-job] .local-condition [title="WAITING"]').count(),12);
  await act(page,"follow");
  await ready(page);
  await act(page,"follow");
  await ready(page);
  step("queue pagination, cancel queued task");
  await act(page,"next");
  await ready(page);
  assert.equal(await page.locator("[data-job]").count(),4);
  await act(page,"previous");
  await ready(page);
  await page.locator("[data-job]").nth(1).locator('[data-action="cancel"]').click();
  await confirm(page);
  await ready(page);
  assert.equal(await page.locator('[data-job] [title="CANCELLED"]').count(),1);
  assert.equal(await page.locator('[data-job] [title="CANCELLED_BY_OPERATOR"]').innerText(),"操作员取消");
  await shot(page,"paused");
  if (!legacy) await rejectActiveReport(page);
  if (schema>=8003) await scheduleQueue(page);
  step("narrow screen and keyboard navigation");
  await page.setViewportSize({width:390,height:844});
  await width(page);
  await shot(page,"queue-mobile");
  await page.locator("#menu-open").focus();
  await page.keyboard.press("Enter");
  assert.equal(await page.locator("#menu-open").getAttribute("aria-expanded"),"true");
  await act(page,"theme");
  assert.equal(await page.locator("html").getAttribute("data-theme"),"dark");
  await act(page,"theme");
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("#menu-open").getAttribute("aria-expanded"),"false");
  await navigate(page,"agents","Agent 授权");
  assert.equal(await page.locator('#delegate [name=role] option[value="report"]').count(),0);
  await page.locator("#delegate [name=role]").selectOption("execute");
  await page.locator("#delegate [type=submit]").click();
  await confirm(page,true);
  await ready(page);
  await shot(page,"grant-mobile");
  await act(page,"revoke");
  await confirm(page);
  await ready(page);
  assert.equal(await page.locator('[data-action="revoke"]').count(),0);
  await navigate(page,"settings","服务与诊断");
  await shot(page,"settings-mobile");
  if (!legacy) {
    step("preview and download aggregate diagnostics on narrow screen");
    const snapshot=await exportData(page,"diagnostics");
    assert.equal(snapshot.diagnostics.format,"local-diagnostics-1");
    assert.equal(snapshot.diagnostics.schema,schema);
    assert.deepEqual(snapshot.diagnostics.active_grants,{
      read:0,prepare:0,execute:0,...(schema>=8004?{submit:0}:{}),...(schema>=8006?{report:0}:{}),
      ...(schema>=8009?{watch:0}:{}),...(schema>=8011?{race:0}:{}),UNKNOWN:0
    });
    assert(snapshot.diagnostics.storage.ledger_bytes>0);
    assert.equal(snapshot.diagnostics.queue.states.QUEUED,15);
    assert.match(snapshot.sha256,/^[0-9a-f]{64}$/);
    // This fixed diagnostics schema uses only ASCII strings and integral numbers.
    const canonical=JSON.stringify(snapshot.diagnostics,(_,v)=>v && typeof v==="object" && !Array.isArray(v)?
      Object.fromEntries(Object.keys(v).sort().map(key=>[key,v[key]])):v);
    assert.equal(createHash("sha256").update(canonical).digest("hex"),snapshot.sha256);
    assert(!JSON.stringify(snapshot).includes("分类对照 01"));
    if (canReopen) {
      const state=cli("status");
      for (const forbidden of [state.instance,state.controller,home]) {
        assert(!JSON.stringify(snapshot).includes(JSON.stringify(forbidden).slice(1,-1)));
      }
    }
    await ready(page);
  }
  await act(page,"resume");
  await confirm(page);
  await ready(page);
  step("background training after closing GUI");
  if (canReopen) {
    const active=cli("status");
    assert(active.counts.QUEUED+active.counts.RUNNING>0);
    await page.close();
    page=await paired(launcher());
    const resumed=cli("status");
    assert.equal(resumed.instance,active.instance);
    assert.equal(resumed.controller,active.controller);
  }
  await page.setViewportSize({width:1440,height:980});
  await navigate(page,"tasks","任务中心");
  await act(page,"follow");
  await page.locator('[data-job] [title="SUCCEEDED"]').first().waitFor({timeout:60000});
  await ready(page);
  await shot(page,"tasks");
  const firstSuccess=page.locator('[data-job]:has([title="SUCCEEDED"])').first();
  const original=await firstSuccess.getAttribute("data-job");
  await firstSuccess.locator(".run-link").click();
  await show(page,"任务详情");
  await ready(page);
  step("reassemble two metric pages and verify export");
  assert.equal(await page.locator(".sample-table tbody tr").count(),55);
  assert.equal(await page.locator(".chart-grid .curve").count(),5);
  const last=page.locator(".chart-grid [data-sample][tabindex='0']").first();
  await last.focus();
  await page.keyboard.press("Enter");
  await page.locator("dialog[open] #dialog-title").getByText(/第 55 轮/).waitFor();
  await page.locator("#dialog-close").click();
  const trace=await exportData(page,"export-trace");
  assert.equal(trace.points.length,55);
  assert.equal(trace.task.id,original);
  assert.equal(trace.task.state,"SUCCEEDED");
  assert.match(trace.checkpoint,/^[a-f0-9]{64}$/);
  const csv=(await exportData(page,"export-csv")).trim().split("\r\n");
  assert.equal(csv.length,56);
  assert.equal(csv[0],"epoch,samples,lr,loss,val_loss,accuracy,f1,uar");
  assert.equal(Number(csv.at(-1).split(",")[4]),trace.points.at(-1).val_loss);
  await shot(page,"trace");
  await page.setViewportSize({width:390,height:844});
  await width(page);
  await shot(page,"trace-mobile");
  await page.setViewportSize({width:1440,height:980});
  await act(page,"depend");
  await show(page,"新建实验");
  assert.equal(await page.locator('[name="after"]').inputValue(),original);
  await navigate(page,"home","总览");
  step("drain existing queue, observe completion");
  await act(page,"drain");
  await confirm(page);
  await ready(page);
  await navigate(page,"tasks","任务中心");
  await act(page,"follow");
  await page.locator('[data-job] [title="SUCCEEDED"]').nth(10).waitFor({timeout:105000});
  await ready(page);
  await shot(page,"completed");
  for (const item of await page.locator("[name=compare-local]").all()) await item.check();
  await act(page,"compare-local");
  await show(page,"结果对比");
  await ready(page);
  const summary=await exportData(page,"export-report");
  assert.equal(summary.report.total,12);
  assert.equal(summary.report.n,11);
  assert.equal(summary.report.missing,1);
  assert.equal(summary.report.groups.length,4);
  assert.equal(summary.tasks.length,12);
  assert.match(summary.report.evidence,/^[a-f0-9]{64}$/);
  await width(page);
  await shot(page,"compare");
  const reportId=legacy?null:await history(page,summary,trace);
  await page.setViewportSize({width:390,height:844});
  await width(page);
  await navigate(page,"events","事件记录");
  step("latest milestones and stable cursor pagination");
  const eventKinds=page.locator("tbody tr td:nth-child(3) code");
  assert.equal(await eventKinds.count(),20);
  assert(!(await eventKinds.allTextContents()).includes("PROGRESS"));
  const tail=Number(await page.locator("tbody tr:last-child th").innerText());
  assert(tail>825);
  await page.locator("#milestones").uncheck();
  await ready(page);
  assert((await eventKinds.allTextContents()).includes("PROGRESS"));
  await act(page,"first-events");
  await ready(page);
  await act(page,"next");
  await ready(page);
  assert.equal(await page.locator("tbody tr:first-child th").innerText(),"21");
  await act(page,"recent-events");
  await ready(page);
  assert.equal(Number(await page.locator("tbody tr:last-child th").innerText()),tail);
  await width(page);
  await page.setViewportSize({width:1440,height:980});
  await navigate(page,"home","总览");
  await shot(page,"overview");
  assert(await page.locator('[data-action="resume"]').isVisible());
  step("offline view keeps last evidence and disables writes");
  await page.context().setOffline(true);
  await act(page,"reload");
  await page.locator("#local-warning").getByText(/当前页面保留/).waitFor();
  assert(await page.locator('[data-action="resume"]').isDisabled());
  await shot(page,"offline");
  await page.context().setOffline(false);
  await act(page,"reload");
  await ready(page);
  assert(await page.locator('[data-action="resume"]').isEnabled());
  if (canReopen) {
    step("re-pair retires the old tab");
    const old=page;
    page=await paired(launcher());
    await act(old,"reload");
    await show(old,"需要重新连接");
    await old.close();
  }
  if (reportId) {
    await continueStudy(page,trace,reportId);
    if (managed) page=await restartAndPage(page,reportId,summary);
  }
  if (stop) {
    step("stop and verify offline state");
    await navigate(page,"settings","服务与诊断");
    await act(page,"stop");
    await confirm(page);
    await show(page,"已请求停止服务");
    if (canReopen) {
      const limit=Date.now()+10000;
      while (Date.now()<limit) {
        const state=cli("status");
        if (state.service==="STOPPED") {stopped=true;break;}
        await new Promise(resolve=>setTimeout(resolve,250));
      }
      assert(stopped);
    }
  }
  assert.deepEqual(errors,[]);
  console.log("Verified %d pairing(s), 16 grid tasks, 55 epochs, 12 comparisons, 390px + desktop.",pages);
  if (reportId) console.log("Verified independent 200-epoch continuation, immutable reports and export.");
  if (schema>=8003 && managed) console.log("Verified queue filters, hold, CLI conflict, restart, drain and release.");
  if (schema>=8004 && managed) console.log("Verified paired deltas, denominator, individual curves, exclusions and download.");
}

try {
  if (upgrade) await restoredController();
  else await run();
} catch (error) {
  // Do not echo private file paths, URLs, pairing fragments or browser payloads.
  console.error("Controller browser failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) {
    console.error("Assertion %s",error.operator);
  }
  const frames=String(error.stack || "").matchAll(/controller-browser\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started && !stopped) {
    try {stopped=cli("stop").service==="STOPPED";} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (container && stopped && realpathSync(container).startsWith(realpathSync(tmpdir())+sep+"labmoor-browser-")) {
    rmSync(container,{recursive:true});
  }
}
