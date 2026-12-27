/** Actual loopback research workbench and isolated synthetic protocol peer.
 * LABMOOR_TEST_PYTHON=/path/to/python node tools/check-transfer-review.mjs --source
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

const fixture=join(root,"tests/transfer_view_fixture.py");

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
  fixtureLines.push(...Array.from(msg.toString().matchAll(/transfer_view_fixture\.py", line (\d+)/g),m=>m[1]));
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
  const page=await browser.newPage({viewport:{width:1440,height:960},locale:"zh-CN"});
  page.setDefaultTimeout(18000);
  page.on("pageerror",()=>errors++);
  page.on("dialog",async d=>{ errors++; await d.dismiss(); });
  await page.route("**/*",async route=>{
    const req=route.request();
    const url=req.url();
    if (url!==uri && new URL(url).origin!==origin) { errors++; return route.abort(); }
    if (url===origin+"/v1/action") {
      const {action,args}=req.postDataJSON();
      if (!["index","detail","sync-list","sync-intent","review","approve","pull",
        "stop","object-health","download-finalize"].includes(action)) { errors++; return route.abort(); }
      calls.push({action,args:["review","object-health","download-finalize","sync-list"].includes(action)?args:null});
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
const row=key=>find('tr[data-key="'+key+'"]');
const approving=()=>find("#dialog[open] #dialog-approve");
const review=()=>button("task-recommend").press("Enter");
const active=(route,mode)=>ready('.tabs [href="#'+route+'/'+mode+'"][aria-current="page"]');
const emptyNext=()=>ready(".transfer-suggestion:not([data-batch])");
function step(label) {
  stage=label;
  console.log("Transfer review · %s",label);
}

async function screen(key,focus) {
  const folder=process.env.LABMOOR_TEST_SHOTS;
  if (folder) {
    if (focus) await focus.evaluate(el=>el.scrollIntoView({block:"center"}));
    await page.screenshot({path:join(folder,"transfer-"+key+".png"),animations:"disabled"});
  }
  const overflow=await page.evaluate(()=>[document.documentElement,
    ...document.querySelectorAll(".library,.transfer-suggestion,.task-table,.object-report,.dialog-body")]
      .filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+1)
      .map(el=>[el.tagName,el.clientWidth,el.scrollWidth]));
  if (overflow.length) console.error("Overflow at %s · %j",key,overflow);
  assert.equal(overflow.length,0);
}

async function nav(route) {
  if (page.viewportSize().width===phone.width) await button("menu").click();
  await find('.nav-item[href="#'+route+'"]').click();
  await active(route,route==="sync"?"pending":"all");
}
async function tab(mode,route="sync") {
  await find('.tabs [href="#'+route+'/'+mode+'"]').click();
  await active(route,mode);
  assert.equal(last("sync-list").mode,mode);
}
async function select(id,value) {
  const response=page.waitForResponse(r=>r.url().endsWith("/v1/action") &&
    r.request().postDataJSON().action==="sync-list");
  await find(id).selectOption(value);
  await (await response).finished();
  await ready(id);
  assert.equal(await find(id).inputValue(),value);
}
async function close() {
  await find("#dialog[open] #dialog-close").click();
  await find("#dialog[open]").waitFor({state:"detached"});
  await ready("main");
}
async function save(key) {
  const response=page.waitForResponse(r=>r.url().endsWith("/v1/action") &&
    r.request().postDataJSON().action==="sync-list");
  await button("task-save",row(key)).click();
  await (await response).finished();
  await ready(".library");
}
async function healthPrompt(key) {
  const before=count("object-health");
  await find('[data-action="object-health"][data-value="'+key+'"]').press("Enter");
  await approving().waitFor();
  const text=await find("#dialog").innerText();
  assert.match(text,/单个对象最大 16 GiB/);
  assert.match(text,/不连接远端/);
  assert.equal(count("object-health"),before);
}

async function report(run,key,transfer,claim,shot) {
  const read=count("object-health"),reviews=count("review"),approvals=count("approve");
  await healthPrompt(key);
  await approving().press("Enter");
  const body=find("#dialog[open] .object-report");
  await body.waitFor();
  const text=await body.innerText();
  assert.match(text,transfer);
  if (claim) assert.match(text,claim);
  assert.doesNotMatch(text,/private-marker|known_hosts|fixture|https?:|\.invalid|downloads|userprofile/i);
  assert.deepEqual(last("object-health"),{run,key});
  assert.equal(count("object-health"),read+1);
  assert.equal(count("review"),reviews);
  assert.equal(count("approve"),approvals);
  if (shot) await screen(shot);
  await close();
}
async function staleRead(key) {
  await healthPrompt(key);
  let release;
  const hold=new Promise(done=>{release=done;});
  const pending=page.waitForRequest(r=>r.url().endsWith("/v1/action") &&
    r.postDataJSON().action==="object-health");
  intercept={action:"object-health",send:async route=>{
    await hold;
    return route.continue();
  }};
  try {
    await approving().click();
    await pending;
    await page.goBack();
  } finally {release();}
  await active("sync","all");
  assert.equal(intercept,null);
  assert.equal(await find("#dialog[open],.object-report:visible").count(),0);
}

async function independent({run,keys}) {
  const raw=keys["metrics.json"],model=keys["epoch.pt"];
  step("verified raw artifact, first analysis requires an explicit decision");
  await nav("sync");
  await tab("analysis");
  assert.equal(await find(".sync-row").count(),1);
  assert.equal(count("object-health"),0);
  assert.match(await row(raw).innerText(),/完整核验/);
  assert.match(await row(raw).locator(".analysis-progress").innerText(),/未核验[\s\S]+已读 0 B[\s\S]+512 KiB/);
  await screen("analysis");
  await button("task-read",row(raw)).click();
  await approving().waitFor();
  assert.deepEqual(last("review"),{operation:"collect",params:{run,names:["metrics.json"]}});
  await close();
  await healthPrompt(raw);
  await close();
  assert.equal(count("object-health"),0);
  await report(run,raw,/发布副本已核验/,/不适用/);
  await tab("next");
  await emptyNext();
  assert.equal(count("approve"),0);
  await tab("all");
  assert.equal(await find('[data-kind="log"] [data-action="object-health"]').count(),0);
  assert.match(await row(keys.stderr).innerText(),/仍需一次空读取/);
  await row(model).locator(".run-link").click();
  await ready(".output-table");
  assert.equal(await find(".output-table .analysis-progress").count(),3);
  await page.setViewportSize(phone);
  await screen("outputs-phone",find(".output-table"));
  await report(run,model,/发布副本已核验/,/未完成比对|没有声明/,"offline-phone");
  await staleRead(model);
  await page.setViewportSize(desktop);
  step("actual run-level source warning remains separate from per-object integrity");
  assert.equal(await advance("offline"),"changed");
  await tab("analysis");
  assert.match(await row(raw).innerText(),/内容变化[\s\S]+未必涉及此文件/);
  assert.match(await row(raw).innerText(),/完整核验/);
  assert.equal(await button("task-read",row(raw)).count(),1);
  await tab("all");
  assert.match(await row(keys.stdout).innerText(),/未必涉及此文件/);
  await tab("next");
  await emptyNext();
  assert.equal(await advance("clear-warning"),"restored");
  await tab("all");
  assert.doesNotMatch(await row(raw).innerText(),/未必涉及此文件/);
}

async function collection({run,keys}) {
  step("stale two-file suggestion, keyboard, project and run scope");
  const project=await find('#file-project option:not([value=""])').first().getAttribute("value");
  assert(project);
  await select("#file-project",project);
  await select("#file-run",run);
  await save(keys.stdout);
  await save(keys.stderr);
  await tab("next");
  await ready('[data-batch="collect"]');
  assert.equal(await find(".sync-row").count(),2);
  assert.equal(await find('[name="task-file"]').count(),0);
  assert.deepEqual(last("sync-list"),{mode:"next",page:0,run,project_scope:project});
  await screen("two-files");
  const before=count("review");
  assert.equal(await advance("withdraw"),"withdrawn");
  await review();
  await find('#dialog[open] h2:text-is("建议已变化")').waitFor();
  await close();
  assert.equal(count("review"),before);
  assert.equal(await find(".sync-row").count(),1);
  await tab("all");
  await save(keys.stderr);
  await tab("next");
  await review();
  await approving().waitFor();
  const args=last("review");
  assert.equal(args.operation,"collect");
  assert.equal(args.params.run,run);
  assert.deepEqual(args.params.names.slice().sort(),["stderr","stdout"]);
  assert.match(await find("#dialog").innerText(),/原始 Attempt/);
  await close();
  assert.equal(count("approve"),0);
  assert.equal(count("pull"),0);
  await review();
  await approving().press("Enter");
  await emptyNext();
  assert.equal(count("approve"),1);
  assert.equal(count("pull"),1);
  await tab("all");
  assert.match(await row(keys.stderr).locator(".analysis-progress").innerText(),/已核验[\s\S]+已读 0 B/);
  assert.doesNotMatch(await row(keys.stderr).innerText(),/仍需一次空读取/);
}

async function finishText({run,keys}) {
  step("partial text resumes at its own cursor, late mismatch coexists with a verified replica");
  assert.equal(await advance("pause-text"),"paused");
  await tab("analysis");
  const raw=keys["metrics.json"];
  assert.match(await row(raw).locator(".analysis-progress").innerText(),/已读 512 KiB · 余 17 B[\s\S]+下次最多 17 B/);
  await button("theme").click();
  await page.setViewportSize(phone);
  await screen("paused-phone",row(raw));
  await tab("next");
  await ready('[data-batch="collect"]');
  assert.match(await find(".transfer-suggestion").innerText(),/上限 17 B/);
  await screen("suggestion-phone",find(".transfer-suggestion"));
  await review();
  await approving().waitFor();
  assert.deepEqual(last("review"),{operation:"collect",params:{run,names:["metrics.json"]}});
  await approving().click();
  await emptyNext();
  assert.equal(count("pull"),2);
  await tab("analysis");
  assert.equal(await find(".sync-row").count(),0);
  await find('.sync-intro a[href="#results"]').click();
  await active("results","all");
  await tab("checkpoint","results");
  await report(run,keys["epoch.pt"],/发布副本已核验/,/生成端声明冲突/,"conflict-phone");
  assert.equal(await advance("conflict"),"damaged");
  await tab("artifact","results");
  await report(run,raw,/核验失败/,/LOCAL_OBJECT_CHANGED/);
  assert.equal(count("approve"),2);
  await page.close();
}
async function checkpoint(data,publish) {
  step(publish?"recover a sealed object with a separate local confirmation":"download exactly one reviewed checkpoint");
  const {run,key}=data;
  page=await launch(data);
  const previous=count("approve"),requests=count("review"),pulls=count("pull");
  await nav("results");
  await tab("checkpoint","results");
  await report(run,key,publish?/已封存/:/仅有索引/,null,publish?"sealed":"indexed");
  await find('.sync-intro a[href="#sync"]').click();
  await active("sync","pending");
  await tab("next");
  const op=publish?"finalize":"download";
  await ready('[data-batch="'+op+'"]');
  assert.equal(await find(".sync-row").count(),1);
  assert.match(await find(".transfer-suggestion").innerText(),publish?/仅本机/:/需连接原节点/);
  await review();
  await approving().waitFor();
  assert(await approving().isDisabled());
  await close();
  assert.equal(count("approve"),previous);
  assert.equal(count("download-finalize"),0);
  await review();
  await approving().waitFor();
  if (publish) {
    assert.equal(count("review"),requests);
    assert.match(await find("#dialog").innerText(),/本机核验发布/);
  } else {
    assert.deepEqual(last("review"),{operation:"download",params:{run,key}});
    assert.match(await find("#dialog").innerText(),/单次授权/);
  }
  await find("#acknowledge").check();
  await approving().press("Enter");
  if (publish) {
    await find('#dialog[open] h2:text-is("本机副本已核验")').waitFor();
    assert.deepEqual(last("download-finalize"),{run,key});
    await close();
  }
  await emptyNext();
  assert.equal(count("approve"),previous+Number(!publish));
  assert.equal(count("pull"),pulls+Number(!publish));
  await tab("verified");
  await report(run,key,/发布副本已核验/);
  await page.close();
}

try {
  const data=await advance();
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  page=await launch(data);
  await independent(data);
  await collection(data);
  await finishText(data);
  await checkpoint(await advance("next"),false);
  await checkpoint(await advance("next"),true);
  await browser.close();
  browser=null;
  child.stdin.end("done\n");
  assert.equal(await bounded(exit,15000),0);
  assert.equal(errors,0);
  console.log("Transfer review passed · %s · real loopback, disposable synthetic transport · 1440 and 390 px.",
    wheel?"wheel":"source");
} catch (err) {
  const lines=Array.from(String(err.stack || "").matchAll(/check-transfer-review\.mjs:(\d+)/g),m=>m[1]);
  console.error("Failed during %s (%s) · script %s · fixture %s",stage,err.name,lines.join(","),fixtureLines.join(","));
  process.exitCode=1;
} finally {
  if (browser) await browser.close().catch(()=>{});
  if (!child.stdin.writableEnded) child.stdin.end();
  await bounded(exit,5000).catch(()=>child.kill());
}
