/** Actual loopback research workbench and isolated synthetic protocol peer.
 * LABMOOR_TEST_PYTHON=/path/to/python node tools/check-research-matrix.mjs --source
 * Select --require-wheel to verify an installed wheel. For an app without pytest,
 * point LABMOOR_TEST_SUPPORT to the test environment's site-packages directory.
 */
import {strict as assert} from "node:assert";
import {spawn} from "node:child_process";
import {existsSync} from "node:fs";
import {join} from "node:path";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright-core";

const root=fileURLToPath(new URL("../",import.meta.url));
const dev=join(root,".venv/p00q-dev",process.platform==="win32"?"Scripts/python.exe":"bin/python");
const python=process.env.LABMOOR_TEST_PYTHON || (existsSync(dev)?dev:"python");
const args=process.argv.slice(2);
const wheel=args.includes("--require-wheel");
if (args.length>1 || args.some(a=>!["--source","--require-wheel"].includes(a)) ||
    wheel && !process.env.LABMOOR_TEST_PYTHON) {
  console.error("Choose --source (default) or --require-wheel with LABMOOR_TEST_PYTHON.");
  process.exit(2);
}

const fixture=join(root,"tests/report_library_fixture.py");

async function bounded(promise,ms) {
  let timer;
  try {
    return await Promise.race([promise,new Promise((_,reject)=>{
      timer=setTimeout(()=>reject(new Error("timeout")),ms);
    })]);
  } finally {
    clearTimeout(timer);
  }
}

const child=spawn(python,["-I","-B","-X","utf8",fixture,wheel?"wheel":"source",
  process.env.LABMOOR_TEST_SUPPORT || ""],{
  cwd:root,windowsHide:true,stdio:["pipe","pipe","pipe"]
});
let stage="fixture",browser,errors=0;
const fixtureLines=[];
child.stderr.on("data",msg=>{
  errors++;
  fixtureLines.push(...Array.from(msg.toString().matchAll(/report_library_fixture\.py", line (\d+)/g),m=>m[1]));
});
child.stdin.on("error",()=>errors++);
const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
const exit=new Promise(resolve=>{
  child.on("error",()=>resolve(2));
  child.on("close",resolve);
});
async function advance(event) {
  if (event) child.stdin.write(event+"\n");
  return JSON.parse((await bounded(lines.next(),40000)).value);
}

const calls=[];
let intercept=null;
async function launch({uri,origin}) {
  assert.match(origin,/^http:\/\/127\.0\.0\.1:[0-9]+$/);
  assert.equal(new URL(uri).protocol,"file:");
  const page=await browser.newPage({viewport:{width:1440,height:960},locale:"zh-CN",timezoneId:"Asia/Shanghai"});
  page.setDefaultTimeout(18000);
  page.on("pageerror",()=>errors++);
  page.on("dialog",async d=>{ errors++; await d.dismiss(); });
  await page.route("**/*",async route=>{
    const req=route.request();
    const url=req.url();
    if (url!==uri && new URL(url).origin!==origin) { errors++; return route.abort(); }
    if (url===origin+"/v1/action") {
      const {action,args}=req.postDataJSON();
      if (!["index","detail","report-list","report-show","report-curve","report-rows","tensorboard"].includes(action)) { errors++; return route.abort(); }
      calls.push({action,args});
      if (intercept && intercept.action===action) {
        const fault=intercept;
        intercept=null;
        return fault.send(route);
      }
    }
    return route.continue();
  });
  await page.goto(uri,{waitUntil:"commit"});
  await page.locator("#shell:not([aria-busy]) main").waitFor();
  assert.equal(new URL(page.url()).origin,origin);
  assert(!page.url().includes("pair="));
  return page;
}


let page;
const desktop={width:1440,height:960},phone={width:390,height:844};
const find=q=>page.locator(q);
const ready=selector=>find("#shell:not([aria-busy]) "+selector).first().waitFor();
const button=(action,inScope=page)=>inScope.locator('button[data-action="'+action+'"]:visible').first();
const count=name=>calls.filter(c=>c.action===name).length;
const last=name=>calls.findLast(c=>c.action===name)?.args;
const approving=()=>find("#dialog[open] #dialog-approve");
function step(label) {
  stage=label;
  console.log("Report library · %s",label);
}

async function screen(key,focus) {
  const folder=process.env.LABMOOR_TEST_SHOTS;
  if (folder) {
    await find("#notice.show").waitFor({state:"hidden"});
    if (focus) await focus.evaluate(el=>el.scrollIntoView({block:"center"}));
    await page.screenshot({path:join(folder,"report-library-"+key+".png"),animations:"disabled"});
  }
  const overflow=await page.evaluate(()=>[document.documentElement,
    ...document.querySelectorAll("#saved-library,#saved-library .panel,.saved-row,.saved-cards article,.dialog-body,.page-heading")]
      .filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+1)
      .map(el=>[el.tagName,el.clientWidth,el.scrollWidth]));
  if (overflow.length) console.error("Overflow at %s · %j",key,overflow);
  assert.equal(overflow.length,0);
}


const keyRoute=key=>"#saved-report/"+key;
const library=()=>find('a[href="#saved-reports"]:visible').first();
const experiment=n=>find('[data-action="saved-experiment"][data-value="'+n+'"]');
const graph=()=>find("#saved-graph");
const dialog=()=>find("#dialog[open]");
const idle=()=>ready("main");
const text=async()=>find("main").innerText();
const clean=async()=>{
  assert.equal(errors,0);
  assert.doesNotMatch(await text(),/private-never-display|private-argv|metrics\.json|epoch\.pt|tensorboard\/|\/fixture/);
};
const search=async key=>{
  const input=find("#saved-search input");
  await input.fill(key);
  await input.press("Enter");
};
const go=async hash=>{
  await page.evaluate(fragment=>new Promise(resolve=>{
    addEventListener("hashchange",()=>resolve(),{once:true});
    location.hash=fragment;
  }),hash);
};
const fault=async code=>{
  await ready("#saved-error");
  assert((await text()).includes(code));
  assert.equal(await find("#saved-experiment,#saved-rows,#saved-graph,.saved-comparison,.saved-cards").count(),0);
  assert.equal(await find('[data-action="saved-events"]').count(),0);
  await clean();
};

async function catalogue(data) {
  step("unverified directory, skipped names, broken entry and cursor pages");
  await library().press("Enter");
  await ready("#saved-catalogue");
  assert.equal(await find(".saved-cards article").count(),6);
  assert.match(await text(),/目录 · 7 项/);
  assert.match(await text(),/另跳过 1 项/);
  assert.deepEqual(last("report-list"),{limit:6});
  assert.equal(count("report-show"),0);
  const changed=find('[data-saved-key="'+data.damaged+'"]');
  assert.match(await changed.innerText(),/待核验/);
  assert.match(await find(".saved-cards article").first().innerText(),/文件异常/);
  const cursor=await find(".saved-cards article").last().getAttribute("data-saved-key");
  await screen("desktop-list");
  await clean();
  await button("saved-next").click();
  await ready("#saved-catalogue");
  assert.equal(await find(".saved-cards article").count(),1);
  assert.deepEqual(last("report-list"),{limit:6,after:cursor});
  await find('.saved-cards a').press("Enter");
  await fault("REPORT_FILE_CHANGED");
  assert.equal(last("report-show").report,"f".repeat(64));
  await find('main [href="#saved-reports"]').click();
  await ready("#saved-catalogue");
  assert(await button("saved-next").isDisabled());
  await button("saved-prev").click();
  await ready("#saved-catalogue");
  await changed.locator("a").click();
  await fault("REPORT_FILE_CHANGED");
  await screen("changed");
  const before=calls.length;
  for (const bad of ["0".repeat(63),data.key+"/extra",data.key.toUpperCase()]) {
    await search(bad);
    assert.equal(calls.length,before);
  }
  await go(keyRoute("not-a-digest"));
  await fault("INVALID_REPORT");
  assert.equal(calls.length,before);
  await search(data.key);
  await ready("#saved-experiment");
  assert.deepEqual(last("report-show"),{report:data.key});
  assert.equal(count("report-rows"),0);
  assert.equal(count("report-curve"),0);
  assert.equal(count("tensorboard"),0);
  assert.match(await text(),/已核验 · v3/);
  assert.match(await text(),/仅保留最近一段/);
  assert.match(await find(".saved-comparison").innerText(),/相对首列 0\.125/);
  await screen("desktop-report");
  await find(".saved-origin summary").press("Enter");
  assert((await find(".saved-origin").innerText()).includes(data.first));
  await button("zone").click();
  assert.equal(await find("[data-saved-zone]").first().textContent(),"UTC");
  await clean();
  await find(".saved-origin summary").press("Enter");
}

async function readCurve(field) {
  await find("#saved-column select").selectOption(field);
  await find("#saved-column button").press("Enter");
  await ready("#saved-graph");
}

async function rowsAndCurve(data) {
  step("1,024 history positions, gaps, keyboard row and exact CSV proof");
  await readCurve("loss");
  assert.deepEqual(last("report-curve"),{report:data.key,experiment:1,field:"loss"});
  assert.match(await text(),/有值 1023 \/ 1024/);
  assert.equal(await page.evaluate(()=>document.activeElement.id),"saved-graph");
  assert.equal((await graph().locator("path").getAttribute("d")).split("M").length-1,2);
  await graph().press("ArrowRight");
  assert.match(await find("#saved-reading").innerText(),/历史 2 · loss = 缺值/);
  await graph().press("End");
  assert.equal(await graph().getAttribute("aria-valuenow"),"1024");
  await graph().press("Home");
  for (let i=0;i<12;i++) await graph().press("ArrowRight");
  assert.equal(count("report-rows"),0);
  await screen("desktop-curve",graph());
  await graph().press("Enter");
  await ready("#saved-row-13");
  assert.equal(await page.evaluate(()=>document.activeElement.id),"saved-row-13");
  assert.deepEqual(last("report-rows"),{report:data.key,experiment:1,after:12,limit:12});
  const row=find("#saved-row-13");
  const proof=await row.innerText();
  for (const phrase of ["历史 13","CSV 第 "+data.target.line+" 行","偏移 "+data.target.offset+" B",
    "长度 "+data.target.length+" B",data.target.sha256,"0.06666666666666667"]) assert(proof.includes(phrase));
  await screen("desktop-row",row);
  await button("saved-rows").click();
  await ready("#saved-row-1");
  assert.equal(await find(".saved-row").count(),12);
  assert.equal(last("report-rows").after,0);
  await find('.saved-row').first().locator("summary").click();
  await find('[data-action="saved-rows"]').last().click();
  await ready("#saved-row-13");
  assert.equal(last("report-rows").after,12);
  await find("#saved-number").fill("1025");
  await find("#saved-number").press("Enter");
  await ready("#saved-row-1025");
  assert.match(await find("#saved-row-1025").innerText(),/汇总 1/);
  assert.match(await find("#saved-row-1025").innerText(),/CSV 第 1026 行/);
  assert(await find('[data-action="saved-rows"]').last().isDisabled());
  await button("saved-back").click();
  assert.equal(await page.evaluate(()=>document.activeElement.id),"saved-graph");
  await clean();

  step("second experiment, click an exact chart point and inspect original global line numbers");
  await experiment(2).click();
  await ready("#saved-experiment");
  assert.equal(await find("#saved-graph,#saved-rows").count(),0);
  await readCurve("accuracy");
  assert.deepEqual(last("report-curve"),{report:data.key,experiment:2,field:"accuracy"});
  const box=await graph().boundingBox();
  await graph().click({position:{x:Math.round(box.width/2),y:88}});
  await ready("#saved-row-7");
  assert.equal(await page.evaluate(()=>document.activeElement.id),"saved-row-7");
  assert.match(await find("#saved-row-7").innerText(),/CSV 第 1033 行/);
  assert.deepEqual(last("report-rows"),{report:data.key,experiment:2,after:0,limit:12});
  await button("theme").click();
  await page.setViewportSize(phone);
  await screen("phone-curve",graph());
  await screen("phone-row",find("#saved-row-7"));
  await screen("phone-comparison",find(".saved-comparison"));
  const countBefore=calls.length;
  await find("#saved-column select").selectOption("epoch");
  assert.equal(calls.length,countBefore);
  assert.equal(await find("#saved-rows,#saved-graph").count(),0);
  assert.equal(await find("#saved-column select").inputValue(),"epoch");
  await clean();
  await page.setViewportSize(desktop);
}

async function originals(data) {
  step("legacy comparison, independent link, later collection and current Run");
  const checkpoint=calls.length;
  await go(keyRoute(data.old));
  await ready(".saved-comparison details");
  assert.equal(await find("#saved-rows,#saved-graph").count(),0);
  assert.match(await text(),/旧版按项目同名判断/);
  assert.doesNotMatch(await find(".saved-comparison").innerText(),/相对首列/);
  await find(".saved-comparison details summary").click();
  assert.match(await find(".saved-comparison details").innerText(),/实验 2 = 0\.125/);
  await screen("legacy",find(".saved-comparison"));
  assert.deepEqual(calls.slice(checkpoint).map(c=>c.action),["report-show"]);
  await find(".saved-current").click();
  await page.waitForURL("**/#detail/"+data.first);
  await find("main h1").filter({hasText:"实验详情"}).waitFor();
  await idle();
  assert.equal(last("detail").run,data.first);
  await page.goBack();
  await ready(".saved-comparison details");
  await go(keyRoute(data.empty));
  await ready("#saved-experiment");
  assert.match(await text(),/没有核验指标/);
  assert.equal(await find("#saved-history,[data-action=saved-events]").count(),0);
  await go(keyRoute(data.last));
  await ready("#saved-history");
  assert.match(await text(),/最后一条历史记录/);
  await button("saved-rows").click();
  await ready("#saved-rows");
  assert.equal(await find(".saved-row").count(),2);
  assert.doesNotMatch(await find("#saved-rows").innerText(),/汇总/);
  assert.match(await find("#saved-rows").innerText(),/1e-8/);
  await page.reload();
  await ready("#saved-experiment");
  assert.deepEqual(last("report-show"),{report:data.last});
  assert.equal(await find("#saved-rows").count(),0);
  await clean();
}

async function tensorboard(data) {
  step("separate TensorBoard preview, cancellation and explicit approval");
  await go(keyRoute(data.key));
  await ready("[data-action=saved-events]");
  await button("saved-events").click();
  await approving().waitFor();
  assert.deepEqual(last("tensorboard"),{report:data.key,confirm:null});
  assert.match(await dialog().innerText(),/TensorBoard 曲线预览/);
  assert.match(await dialog().innerText(),/2 份事件文件/);
  await screen("tensorboard");
  await page.keyboard.press("Escape");
  await idle();
  assert.equal(count("tensorboard"),1);
  assert.equal(await advance("preview"),"unchanged");
  await button("saved-events").click();
  await approving().waitFor();
  await go(keyRoute(data.old));
  await ready(".saved-comparison details");
  assert.equal(count("tensorboard"),2);
  assert.equal(await dialog().count(),0);
  await go(keyRoute(data.key));
  await ready("[data-action=saved-events]");
  await button("saved-events").click();
  await approving().waitFor();
  await approving().press("Enter");
  await find("#dialog[open] .event-path").waitFor();
  assert.equal(count("tensorboard"),4);
  assert.equal(last("tensorboard").report,data.key);
  assert.match(last("tensorboard").confirm,/^[a-f0-9]{64}$/);
  assert.equal(await find(".event-path").textContent(),"research/reports/"+data.key+"/tensorboard");
  await page.keyboard.press("Escape");
  await idle();
  assert.equal(await advance("published"),"checked");
}

function alter(action,change) {
  intercept={action,send:async route=>{
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    const packet=await response.json();
    change(packet.result);
    await route.fulfill({response,json:packet});
    await response.dispose();
  }};
}

async function boundaries(data) {
  step("injected malformed responses, stale navigation and no hidden retries");
  for (const code of ["LOCAL_CHECK_FAILED","REPORT_HISTORY_UNAVAILABLE"]) {
    intercept={action:"report-show",send:route=>route.fulfill({status:409,json:{error:code}})};
    await button("reload").click();
    await fault(code);
    assert.match(await text(),/路径写法/);
  }
  alter("report-show",p=>p.verified=false);
  await button("reload").click();
  await fault("REPORT_RESPONSE");
  await button("reload").click();
  await ready("#saved-experiment");
  alter("report-curve",p=>p.csv_sha256="0".repeat(64));
  await find("#saved-column button").click();
  await fault("REPORT_RESPONSE");
  await button("reload").click();
  await ready("#saved-history");
  alter("report-rows",p=>p.items[0].values.hidden="private-never-display");
  await button("saved-rows").click();
  await fault("REPORT_RESPONSE");
  await button("reload").click();
  await ready("#saved-history");
  let release;
  const held=new Promise(resolve=>{release=resolve;});
  intercept={action:"report-curve",send:async route=>{
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    await held;
    await route.fulfill({response});
    await response.dispose();
  }};
  const sent=page.waitForRequest(req=>req.url().endsWith("/v1/action") && req.postDataJSON().action==="report-curve");
  await find("#saved-column button").click();
  await sent;
  await go(keyRoute(data.last));
  release();
  await ready("#saved-experiment");
  assert.equal(last("report-show").report,data.last);
  assert.equal(await find("#saved-graph,#saved-rows").count(),0);
  intercept={action:"report-list",send:route=>route.fulfill({status:409,json:{error:"REPORT_INDEX_LIMIT"}})};
  await find('main [href="#saved-reports"]').click();
  await fault("REPORT_INDEX_LIMIT");
  await button("reload").click();
  await ready("#saved-catalogue");
  await page.setViewportSize(phone);
  await screen("phone-list");
  await search(data.key);
  await ready("#saved-history");
  await screen("phone-report",find("#saved-experiment"));
  await readCurve("loss");
  await find("#saved-number").fill("19");
  await find("#saved-number").press("Enter");
  await ready("#saved-row-19");
  step("actual CSV change after replay, clear old rows and block export");
  assert.equal(await advance("change"),"changed");
  const before=count("report-rows");
  await find('[data-action="saved-rows"]').last().click();
  await fault("REPORT_FILE_CHANGED");
  assert.equal(count("report-rows"),before+1);
  assert.equal(count("tensorboard"),4);
  await screen("phone-error");
  assert.equal(intercept,null);
  assert.equal(count("report"),0);
}


try {
  const data=await advance();
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  page=await launch(data);
  await catalogue(data);
  await rowsAndCurve(data);
  await originals(data);
  await tensorboard(data);
  await boundaries(data);
  await page.close();
  await browser.close();
  browser=null;
  child.stdin.end("done\n");
  assert.equal(await bounded(exit,15000),0);
  assert.equal(errors,0);
  console.log("Report library passed · %s · real loopback, disposable synthetic transport · 1440 and 390 px.",
    wheel?"wheel":"source");
} catch (err) {
  const lines=Array.from(String(err.stack || "").matchAll(/check-report-library\.mjs:(\d+)/g),m=>m[1]);
  console.error("Failed during %s (%s) · script %s · fixture %s",stage,err.name,lines.join(","),fixtureLines.join(","));
  process.exitCode=1;
} finally {
  if (browser) await browser.close().catch(()=>{});
  if (!child.stdin.writableEnded) child.stdin.end();
  await bounded(exit,5000).catch(()=>child.kill());
}
