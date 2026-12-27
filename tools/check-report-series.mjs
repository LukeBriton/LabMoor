/** Actual loopback research workbench and isolated synthetic protocol peer.
 * LABMOOR_TEST_PYTHON=/path/to/python node tools/check-report-series.mjs --source
 * Select --require-wheel to verify an installed wheel. For an app without pytest,
 * point LABMOOR_TEST_SUPPORT to the test environment's site-packages directory.
 */
import {strict as assert} from "node:assert";
import {spawn} from "node:child_process";
import {createHash} from "node:crypto";
import {chmodSync,existsSync,readFileSync} from "node:fs";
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

const fixture=join(root,"tests/report_series_fixture.py");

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
  fixtureLines.push(...Array.from(msg.toString().matchAll(/report_series_fixture\.py", line (\d+)/g),m=>m[1]));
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
let intercept=null,downloads=0;
async function launch({uri,origin}) {
  assert.match(origin,/^http:\/\/127\.0\.0\.1:[0-9]+$/);
  assert.equal(new URL(uri).protocol,"file:");
  const page=await browser.newPage({viewport:{width:1440,height:960},locale:"zh-CN",timezoneId:"Asia/Shanghai"});
  page.setDefaultTimeout(18000);
  page.on("download",()=>downloads++);
  page.on("pageerror",()=>errors++);
  page.on("dialog",async d=>{ errors++; await d.dismiss(); });
  await page.route("**/*",async route=>{
    const req=route.request();
    const url=req.url();
    if (url!==uri && new URL(url).origin!==origin) { errors++; return route.abort(); }
    if (url===origin+"/v1/action") {
      const {action,args}=req.postDataJSON();
      if (!["index","report-show","report-series","report-series-preview","report-series-read"].includes(action)) { errors++; return route.abort(); }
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
function step(label) {
  stage=label;
  console.log("Report series · %s",label);
}

async function screen(key,focus) {
  const folder=process.env.LABMOOR_TEST_SHOTS || process.env.LABMOOR_BROWSER_SHOTS;
  if (folder) {
    await find("#notice.show").waitFor({state:"hidden"});
    if (focus) await focus.evaluate(el=>el.scrollIntoView({block:el.clientHeight>innerHeight?"start":"center"}));
    await page.screenshot({path:join(folder,"report-series-"+key+".png"),animations:"disabled"});
  }
  const overflow=await page.evaluate(()=>[document.documentElement,
    ...document.querySelectorAll("#saved-library,#saved-library .panel,#report-series-review,.report-series-fields label,.saved-cards article,.page-heading")]
      .filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+1)
      .map(el=>[el.tagName,el.clientWidth,el.scrollWidth]));
  if (overflow.length) console.error("Overflow at %s · %j",key,overflow);
  assert.equal(overflow.length,0);
}


const keyRoute=key=>"#saved-report/"+key;
const experiment=n=>find('[data-action="saved-experiment"][data-value="'+n+'"]');
const idle=()=>ready("main");
const text=async()=>find("main").innerText();
const clean=async()=>{
  assert.equal(errors,0);
  assert.doesNotMatch(await text(),/private-never-display|private-argv|metrics\.json|epoch\.pt|tensorboard\/|\/fixture/);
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
  assert.equal(await find('[data-action="saved-events"],#report-series,#report-series-review').count(),0);
  await clean();
};

const conversionForm=()=>find("#report-series-form");
const axis=()=>find("#report-series-form [name=axis]");
const split=()=>find("#report-series-form [name=split-0]");
const limited=()=>find("#report-series-form [name=limited]");
const submit=()=>find("#report-series-form button[type=submit]");
const review=()=>find("#report-series-review");
const hash=bytes=>createHash("sha256").update(bytes).digest("hex");
const isAction=(req,action)=>req.url().endsWith("/v1/action") && req.postDataJSON().action===action;
const start=async()=>{
  await button("saved-series").press("Enter");
  await ready("#report-series");
  assert.equal(await page.evaluate(()=>document.activeElement.id),"report-series");
  await clean();
};

async function open(key) {
  if (new URL(page.url()).hash===keyRoute(key)) await button("reload").click();
  else await go(keyRoute(key));
  await ready("#saved-experiment");
  assert.equal(last("report-show").report,key);
  assert.equal(await find("#report-series").count(),0);
  await start();
}

async function select(x,partition) {
  await axis().selectOption(x);
  await split().selectOption(partition);
  if (await limited().count()) await limited().check();
}

async function preview() {
  const reply=page.waitForResponse(r=>isAction(r.request(),"report-series-preview"));
  await submit().press("Enter");
  const received=await reply;
  assert(received.ok());
  const {result}=await received.json();
  await ready("#report-series-review");
  assert.equal(await page.evaluate(()=>document.activeElement.id),"report-series-review");
  const shown=await review().innerText();
  assert(shown.includes(result.digest));
  for (const {sha256,file,bytes} of [result.output,result.index]) {
    assert(shown.includes(sha256) && shown.includes(file) && shown.includes(bytes+" B"));
  }
  assert.equal(await review().locator("button").count(),2);
  await review().locator("summary").click();
  const command=await review().locator("details code").innerText();
  assert(command.includes("--expect "+result.digest+' --check "DIR"'));
  assert.equal(command.includes("--allow-limited"),result.limited);
  for (const c of result.columns) assert(command.includes("--column "+c.field+"="+c.split));
  await clean();
  return result;
}

async function save(p,part,path) {
  const file=p[part];
  const before=count("report-series-read");
  const trigger=page.waitForEvent("download");
  await button("saved-series-"+part).press("Enter");
  const pending=await trigger;
  assert.equal(pending.suggestedFilename(),file.file);
  const destination=join(path,file.file);
  await pending.saveAs(destination);
  if (process.platform!=="win32") chmodSync(destination,0o600);
  await ready("#report-series-message");
  const bytes=readFileSync(destination);
  assert.equal(bytes.length,file.bytes);
  assert.equal(hash(bytes),file.sha256);
  assert.doesNotMatch(bytes.toString("utf8"),/private-never-display|private-argv|metrics\.json|tensorboard\//);
  const chunks=calls.filter(c=>c.action==="report-series-read").slice(before);
  assert.equal(chunks.length,Math.ceil(file.bytes/49152));
  chunks.forEach(({args},i)=>assert.deepEqual(args,{...last("report-series-preview"),part,digest:p.digest,offset:i*49152}));
  return bytes;
}

async function pair(p,path) {
  const lines=(await save(p,"output",path)).toString("utf8").trimEnd().split("\n");
  const proof=JSON.parse((await save(p,"index",path)).toString("utf8"));
  const {digest,index,...body}=p;
  const {lines:anchors,source,...replica}=proof;
  assert.deepEqual(body,replica);
  assert.equal(lines.length,p.summary.rows);
  assert.equal(anchors.length,lines.length);
  anchors.forEach((anchor,i)=>{
    assert.equal(anchor.line,i+1);
    assert.equal(anchor.sha256,hash(lines[i]+"\n"));
  });
  assert.equal(downloads%2,0);
  return {digest,anchors,source,rows:lines.map(line=>JSON.parse(line))};
}

async function conversion(data) {
  step("verified source, sparse retained history, explicit choices and keyboard");
  await open(data.key);
  assert.deepEqual(last("report-series"),{report:data.key,experiment:1});
  assert.equal(await axis().inputValue(),"");
  assert.equal(await split().inputValue(),"");
  assert(!(await limited().isChecked()));
  assert.match(await conversionForm().innerText(),/1023 \/ 1024/);
  assert.deepEqual(await split().locator("option").evaluateAll(list=>list.map(e=>e.value)),
    ["","train","val","test","recorded"]);
  await submit().click();
  assert.equal(await page.evaluate(()=>document.activeElement.name),"axis");
  await page.keyboard.press("ArrowDown");
  assert.equal(await axis().inputValue(),"step");
  await submit().click();
  assert.equal(await page.evaluate(()=>document.activeElement.name),"limited");
  await page.keyboard.press("Space");
  await submit().press("Enter");
  await ready("#report-series-error");
  assert.match(await text(),/REPORT_SERIES_MAPPING/);
  assert.equal(count("report-series-preview"),0);
  await split().selectOption("val");
  await submit().click();
  await ready("#report-series-error");
  assert.match(await text(),/REPORT_SERIES_SPLIT/);
  assert.equal(await review().count(),0);
  await split().selectOption("recorded");
  await screen("desktop-editor",conversionForm());
  const first=await preview();
  assert.deepEqual(last("report-series-preview"),{report:data.key,experiment:1,axis:"step",
    columns:[{field:"loss",split:"recorded"}],allow_limited:true});
  assert.equal(first.limited,true);
  assert.deepEqual([first.source_rows,first.used_rows,first.skipped_rows,first.summary.rows],[1024,1023,1,1023]);
  assert.match(await review().innerText(),/因所选列无值跳过 1 行/);
  assert.equal(count("report-series-read"),0);
  assert.equal(downloads,0);
  await screen("desktop-preview",review());
  step("both actual downloads, complete SHA-256, multiple blocks, original line identities");
  const a=await pair(first,data.targets[0]);
  assert.equal(a.source.run,data.first);
  assert.deepEqual(a.rows.slice(0,2).map(v=>v.step),[3,5]);
  assert.equal(a.rows.at(-1).step,1026);
  assert(a.rows.every(v=>v.split==="train" && Object.hasOwn(v,"loss") && !Object.hasOwn(v,"accuracy")));
  const anchor=a.anchors.find(line=>line.history_row===13);
  assert.deepEqual([anchor.csv_line,anchor.offset,anchor.length,anchor.csv_sha256],Object.values(data.target));
  assert(first.index.bytes>49152);
  await limited().uncheck();
  assert.equal(await review().count(),0);
  await experiment(2).press("Enter");
  await ready("#saved-experiment");
  assert.equal(await find("#report-series").count(),0);
  step("390 px, epoch remap, missing split refusal, explicit validation");
  await page.setViewportSize(phone);
  await start();
  assert.equal(await limited().count(),0);
  await select("epoch","recorded");
  await submit().click();
  await ready("#report-series-error");
  assert.match(await text(),/REPORT_SERIES_SPLIT/);
  await screen("phone-error",conversionForm());
  await split().selectOption("val");
  const second=await preview();
  assert.equal(second.limited,false);
  assert.deepEqual(last("report-series-preview"),{report:data.key,experiment:2,axis:"epoch",
    columns:[{field:"accuracy",split:"val"}],allow_limited:false});
  await screen("phone-preview",review());
  const b=await pair(second,data.targets[1]);
  assert.equal(b.rows.length,13);
  assert.deepEqual(b.rows[0],{step:1,split:"val",accuracy:1/32});
  assert.equal(b.anchors[0].csv_line,1027);
  step("empty history, unavailable report, legacy schema and exponent-form values");
  await open(data.empty);
  assert.equal(await conversionForm().count(),0);
  assert.match(await text(),/没有历史行/);
  await go(keyRoute(data.damaged));
  await fault("REPORT_FILE_CHANGED");
  await open(data.old);
  await screen("phone-editor",conversionForm());
  await select("step","train");
  assert.equal((await preview()).report,data.old);
  await open(data.last);
  await select("step","train");
  const third=await preview();
  const c=await pair(third,data.targets[2]);
  assert.deepEqual(c.rows,[{step:1,loss:0.01,split:"train"},{step:2,loss:1e-8,split:"train"}]);
  assert.equal(downloads,6);
  step("CLI --check all three exported pairs, unmodified report files and journal");
  assert.equal(await advance(JSON.stringify([a.digest,b.digest,c.digest])),"unchanged");
}

function alter(action,mutate) {
  intercept={action,send:async route=>{
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    const packet=await response.json();
    mutate(packet.result);
    await route.fulfill({response,json:packet});
    await response.dispose();
  }};
}

async function delayed(action,trigger,whilePending) {
  let release;
  const held=new Promise(resolve=>{release=resolve;});
  intercept={action,send:async route=>{
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    await held;
    await route.fulfill({response});
    await response.dispose();
  }};
  const sent=page.waitForRequest(req=>isAction(req,action));
  await trigger();
  await sent;
  try { await whilePending(); }
  finally { release(); }
  await idle();
  assert.equal(await review().count(),0);
  assert.equal(downloads,6);
}

async function boundaries(data) {
  step("stale previews on edit or navigation, cancel an in-flight download");
  await page.setViewportSize(desktop);
  await delayed("report-series-read",()=>button("saved-series-index").click(),async()=>{
    assert.match(await find("#report-series-progress").innerText(),/正在核验 provenance.json/);
    await button("saved-series-close").click();
  });
  assert.equal(await find("#report-series").count(),0);
  await start();
  await select("step","train");
  await delayed("report-series-preview",()=>submit().click(),()=>split().selectOption("test"));
  assert.equal(await split().inputValue(),"test");
  assert.equal(await page.evaluate(()=>document.activeElement.name),"split-0");
  await delayed("report-series-preview",()=>submit().click(),()=>go(keyRoute(data.key)));
  await ready("#saved-experiment");
  assert.equal(last("report-show").report,data.key);
  step("reject substituted catalog, changed mapping, wrong digest, offset and corrupt file bytes");
  alter("report-series",p=>p.fields[0].splits.push("private-never-display"));
  await button("saved-series").click();
  await fault("REPORT_SERIES_CHANGED");
  for (const mutate of [p=>p.columns[0].split="test",p=>p.digest="0".repeat(64)]) {
    await open(data.last);
    await select("step","train");
    alter("report-series-preview",mutate);
    await submit().click();
    await fault("REPORT_SERIES_CHANGED");
  }
  for (const mutate of [p=>p.offset++,p=>p.data=Buffer.from("!".repeat(p.bytes)).toString("base64")]) {
    await open(data.last);
    await select("step","train");
    await preview();
    const before=count("report-series-read");
    alter("report-series-read",mutate);
    await button("saved-series-output").click();
    await fault("REPORT_SERIES_CHANGED");
    assert.equal(count("report-series-read"),before+1);
  }
  step("changed original after approval blocks the next read without retry");
  await open(data.key);
  await select("step","train");
  await preview();
  assert.equal(await advance("change"),"changed");
  const before=count("report-series-read");
  await button("saved-series-output").press("Enter");
  await fault("REPORT_FILE_CHANGED");
  assert.equal(count("report-series-read"),before+1);
  assert.equal(downloads,6);
  assert.equal(intercept,null);
}

try {
  const data=await advance();
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  page=await launch(data);
  await conversion(data);
  await boundaries(data);
  await page.close();
  await browser.close();
  browser=null;
  child.stdin.end("done\n");
  assert.equal(await bounded(exit,15000),0);
  assert.equal(errors,0);
  console.log("Report series passed · %s · real loopback, disposable synthetic transport · 1440 and 390 px.",
    wheel?"wheel":"source");
} catch (err) {
  const lines=Array.from(String(err.stack || "").matchAll(/check-report-series\.mjs:(\d+)/g),m=>m[1]);
  console.error("Failed during %s (%s) · script %s · fixture %s",stage,err.name,lines.join(","),fixtureLines.join(","));
  process.exitCode=1;
} finally {
  if (browser) await browser.close().catch(()=>{});
  if (!child.stdin.writableEnded) child.stdin.end();
  await bounded(exit,5000).catch(()=>child.kill());
}
