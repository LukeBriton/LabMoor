/** Exercise the paired GUI against one disposable local-CPU service.
 * LABMOOR_TEST_PYTHON=/absolute/installed/python node tools/controller-browser.mjs
 * node tools/controller-browser.mjs --source   # explicit checkout mode
 * node tools/controller-browser.mjs <launcher-file>   # prepared empty test root
 */
import {strict as assert} from "node:assert";
import {execFileSync} from "node:child_process";
import {existsSync, mkdtempSync, realpathSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

const source=process.argv[2]==="--source";
const external=!!process.argv[2] && !source;
const managed=!external;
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
function cli(...args) {
  assert(home && isAbsolute(home));
  const entry=source?
    ["-c","import sys;sys.path.insert(0,sys.argv.pop(1));from labmoor.cli import main;sys.exit(main())",resolve("src")]:
    ["-m","labmoor"];
  const data=execFileSync(python,["-I","-B",...entry,"controller","--home",home,...args],{
    windowsHide:true,timeout:60000,encoding:"utf8",stdio:["ignore","pipe","pipe"]
  });
  const result=JSON.parse(data);
  assert(result.ok);
  return result;
}
function launcher() {
  const {launcher}=cli("open","--no-browser");
  assert.match(launcher,/^research\/sessions\/open-[a-f0-9]{16}\.html$/);
  return join(home,launcher);
}
async function shot(page,name) {
  if (!shots) return;
  await page.evaluate(()=>window.scrollTo(0,0));
  if (name.includes("mobile") || name==="review") {
    await page.locator("#notice.show").waitFor({state:"hidden"});
  }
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
  const item=await download;
  assert.match(item.suggestedFilename(),/^labmoor-(?:task|report)-[a-f0-9]+\.(?:csv|json)$/);
  const chunks=[];
  for await (const chunk of await item.createReadStream()) chunks.push(chunk);
  await item.delete();
  const raw=Buffer.concat(chunks).toString("utf8");
  return action==="export-csv"?raw:JSON.parse(raw);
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
    path=resolve(process.argv[2]);
    if (home) assert(realpathSync(path).startsWith(realpathSync(home)+sep));
  }
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM});
  console.log("Chromium %s",browser.version());
  step("pair and check clean controller");
  let page=await paired(path);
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
  console.log("Verified %d pairing(s), 16 jobs, 55 epochs, 12 comparisons, 390px + desktop.",pages);
}

try {
  await run();
} catch (error) {
  // Do not echo private file paths, URLs, pairing fragments or browser payloads.
  console.error("Controller browser failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) {
    console.error("Assertion %s",error.operator);
  }
  const frame=String(error.stack || "").match(/controller-browser\.mjs:(\d+):/);
  if (frame) console.error("Line %s",frame[1]);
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
