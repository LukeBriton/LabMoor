/** Exercise the paired GUI against one disposable local-CPU service.
 * LABMOOR_TEST_PYTHON=/absolute/installed/python node tools/controller-browser.mjs
 * node tools/controller-browser.mjs --source   # explicit checkout mode
 * node tools/controller-browser.mjs <launcher-file>   # prepared empty test root
 * Add --dev7 only for the original 8001 candidate with no report archive.
 * LABMOOR_TEST_DEV7_PYTHON=/absolute/dev7/python ... --source --restore-dev7
 */
import {strict as assert} from "node:assert";
import {execFileSync} from "node:child_process";
import {createHash} from "node:crypto";
import {existsSync, mkdtempSync, readFileSync, realpathSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

const legacy=process.argv.includes("--dev7");
const upgrade=process.argv.includes("--restore-dev7");
const entryArg=process.argv.slice(2).find(arg=>!["--dev7","--restore-dev7"].includes(arg));
const source=entryArg==="--source";
const external=!!entryArg && !source;
const managed=!external;
if (upgrade) assert(managed && !legacy && isAbsolute(process.env.LABMOOR_TEST_DEV7_PYTHON || ""));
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
  await act(page,action);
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
  assert.match(item.suggestedFilename(),/^labmoor-(?:task|report|diagnostics)-[a-f0-9]+\.(?:csv|json)$/);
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

async function restartAndPage(page,reportId,summary) {
  step("page through CLI and browser archives after a service restart");
  for (const t of summary.tasks.slice(0,11)) cli("report-save","--tasks",t.id);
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
  return page;
}

async function restoredController() {
  step("exercise the installed dev7 CPU runner in a new isolated root");
  const prior=join(container,"旧根");
  const bundle=join(container,"旧账本.lmb");
  const old=(...args)=>command(process.env.LABMOOR_TEST_DEV7_PYTHON,false,prior,...args);
  assert.equal(old("init").schema,8001);
  const service=old("start");
  let approved,draft,finished,waiting;
  try {
    assert.equal(service.version,"0.1.0.dev7");
    const project=old("register","--name","迁移复核").project.id;
    const prepare=seed=>old("draft","--project",project,"--seeds",String(seed),"--rates","50","--epochs","55").plan;
    const approve=p=>old("approve","--plan",p.id,"--digest",p.digest).plan;
    const enqueue=p=>old("enqueue","--plan",p.id,"--digest",p.digest).tasks[0];
    const first=enqueue(approve(prepare(17)));
    const deadline=Date.now()+60000;
    do {
      finished=old("task","--task",first.id);
    } while (Date.now()<deadline && ["QUEUED","RUNNING"].includes(finished.task.state));
    assert.equal(finished.task.state,"SUCCEEDED");
    assert.equal(old("pause").mode,"PAUSED");
    waiting=enqueue(approve(prepare(18)));
    assert.equal(waiting.state,"QUEUED");
    approved=approve(prepare(19));
    draft=prepare(20);
    old("grant","--project",project,"--role","execute","--seconds","600");
  } finally {
    assert.equal(old("stop").service,"STOPPED");
  }
  step("offline backup and dry-run before restoring into a different root");
  const backup=command(python,source,prior,"backup","--output",bundle);
  assert.equal(backup.schema,8001);
  const pin=createHash("sha256").update(readFileSync(bundle)).digest("hex");
  assert.equal(backup.sha256,pin);
  const args=["--file",bundle,"--sha256",pin];
  assert(cli("verify-backup",...args).verified);
  assert(cli("restore",...args,"--dry-run").dry_run);
  assert(!existsSync(home));
  const restored=cli("restore",...args);
  assert.equal(restored.schema,8002);
  assert.equal(restored.mode,"PAUSED");
  assert.equal(restored.reset_approvals,1);
  assert.equal(restored.revoked,1);
  assert.equal(restored.blocked,1);
  assert.notEqual(restored.controller,service.controller);
  const info=cli("start");
  started=true;
  console.log("Restored version %s · build %s",info.version,info.build);
  assert.equal(info.mode,"PAUSED");
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM});
  const page=await paired(launcher());
  step("restored plans are view-only, historical task keeps its original evidence");
  await navigate(page,"plans","草稿与审批");
  for (const p of [approved,draft]) {
    const inspect=page.locator('[data-action="inspect-plan"][data-value="'+p.id+'"]');
    assert.equal(await inspect.innerText(),"查看原因");
    await inspect.click();
    assert.equal(await page.locator("dialog .confirm-digest").innerText(),p.digest);
    assert.equal(await page.locator("#dialog-approve").count(),0);
    assert.match(await page.locator("dialog").innerText(),/复制参数重建/);
    await page.locator("#dialog-close").click();
    await ready(page);
  }
  await shot(page,"restored-plans");
  await page.setViewportSize({width:390,height:844});
  await navigate(page,"tasks","任务中心");
  assert.match(await page.locator('[data-job="'+waiting.id+'"]').innerText(),/恢复后需要重新审阅/);
  await page.locator('[data-job="'+finished.task.id+'"] .run-link').click();
  await show(page,"任务详情");
  await ready(page);
  assert(await page.locator('[data-action="continue-task"]').isDisabled());
  assert.match(await page.locator(".local-resume").innerText(),/复制参数/);
  const trace=await exportData(page,"export-trace");
  assert.equal(trace.continuation_reason,"RUNTIME_UNVERIFIED");
  assert.equal(trace.checkpoint,finished.checkpoint);
  assert.equal(trace.points.length,55);
  assert.deepEqual(trace.points.slice(0,finished.points.length),finished.points);
  await width(page);
  await shot(page,"restored-task-mobile");
  await saveArchive(page,"save-task");
  assert.match(await page.locator(".local-warnings").innerText(),/部分旧记录/);
  await shot(page,"restored-report-mobile");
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
  assert.equal(current.find(p=>p.id===approved.id).review_blocker,"RUNTIME_UNVERIFIED");
  assert.equal(cli("tasks").items.length,2);
  assert(cli("grants").grants.every(g=>g.revoked));
  assert.equal(cli("status").mode,"PAUSED");
  assert.equal(old("status").service,"STOPPED");
  await page.close();
  stopped=cli("stop").service==="STOPPED";
  assert(stopped);
  assert.deepEqual(errors,[]);
  console.log("Chromium %s · verified restored 8001 history, 8002 review guards and fresh approval.",browser.version());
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
  assert.equal(await page.locator(".local-plans [title=SUCCEEDED]").count(),1);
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
    assert.equal(snapshot.diagnostics.schema,8002);
    assert.deepEqual(snapshot.diagnostics.active_grants,{read:0,prepare:0,execute:0,UNKNOWN:0});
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
  await page.locator('[data-job] [title="SUCCEEDED"]').nth(10).waitFor({timeout:75000});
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
