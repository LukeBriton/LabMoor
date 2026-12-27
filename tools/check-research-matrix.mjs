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

const fixture=join(root,"tests/research_matrix_fixture.py");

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
  fixtureLines.push(...Array.from(msg.toString().matchAll(/research_matrix_fixture\.py", line (\d+)/g),m=>m[1]));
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
      if (!["index","detail","drafts","snapshot","review","approve","replan","withdraw",
        "check-settings","argument-review","matrix-preview","matrix-view","matrix-save"].includes(action)) { errors++; return route.abort(); }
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
  console.log("Research matrix · %s",label);
}

async function screen(key,focus) {
  const folder=process.env.LABMOOR_TEST_SHOTS;
  if (folder) {
    await find("#notice.show").waitFor({state:"hidden"});
    if (focus) await focus.evaluate(el=>el.scrollIntoView({block:"center"}));
    await page.screenshot({path:join(folder,"research-matrix-"+key+".png"),animations:"disabled"});
  }
  const overflow=await page.evaluate(()=>[document.documentElement,
    ...document.querySelectorAll(".reference-picker,.resource-picks,.research-matrix,.argument-row,.argument-panel,.matrix-line,.matrix-row,.matrix-base,.dialog-body,.page-heading")]
      .filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+1)
      .map(el=>[el.tagName,el.clientWidth,el.scrollWidth]));
  if (overflow.length) console.error("Overflow at %s · %j",key,overflow);
  assert.equal(overflow.length,0);
}

const choose=async index=>{
  await find('#argument-result [data-action=argument-apply][data-value="'+index+'"]').press("Enter");
  await idle();
};
async function inspectArguments(parent,confirm,key) {
  await button("argument-review").press("Enter");
  await ready("#argument-result [data-action=argument-apply]");
  assert.deepEqual(last("argument-review"),{plan:parent,confirm});
  assert.equal(await find(".argument-row").count(),4);
  assert((await find(".argument-row").first().textContent()).includes("第 3 行"));
  assert(!(await find("#argument-result").textContent()).includes("fixture never runs"));
  await screen(key,find("#argument-result"));
  await choose(1);
  assert.equal(await input("position").inputValue(),"2");
}
const input=name=>find("#matrix-form [name="+name+"]");
const rows=()=>find(".matrix-row");
const row=n=>rows().nth(n-1);
const preview=()=>find("#matrix-form button[type=submit]").press("Enter");
const idle=()=>ready("main");
const close=async()=>{
  await find("#dialog[open]").waitFor();
  await page.keyboard.press("Escape");
  await find("#dialog[open]").waitFor({state:"hidden"});
  await idle();
};
const submit=async()=>{
  assert(await approving().isDisabled());
  await find("#dialog #acknowledge").press("Space");
  await approving().press("Enter");
};
async function lookup(key) {
  const field=find("#matrix-search input");
  await field.fill(key);
  await field.press("Enter");
}
async function checkPreview(parent,confirm,argv,spec) {
  await ready("#matrix-result .matrix-row");
  assert.equal(await rows().count(),spec.values.length*spec.units.length);
  assert.deepEqual(last("matrix-preview"),{plan:parent,confirm,...spec});
  const actual=(await find(".matrix-vector").allTextContents()).map(raw=>JSON.parse(raw));
  assert.deepEqual(actual,spec.values.flatMap(value=>spec.units.map(unit=>{
    const command=[...argv];
    command[spec.position-1]=value;
    command[spec.unit_position-1]=unit;
    return command;
  })));
  assert.equal(await find(".matrix-vector b").count(),0);
  assert.equal(await find('[data-action="launch"]').count(),0);
  const key=await button("matrix-save").getAttribute("data-value");
  assert.match(key,/^[a-f0-9]{64}$/);
  return key;
}
async function invalid(name,string,code="INVALID_MATRIX") {
  await input(name).fill(string);
  await preview();
  await ready("#matrix-result [role=alert]");
  assert((await find("#matrix-result").innerText()).includes(code));
  assert.equal(await rows().count(),0);
  assert.equal(await find('[data-action="matrix-save"]').count(),0);
}
async function verifyLargeDirectoryForm() {
  step("64 registered directories, 8 experiment inputs and hidden selections");
  await find('.nav-item[href="#new"]').click();
  await ready("#reference-filter");
  const all=find(".resource-picks select"),fields=find(".resource-picks select:visible");
  const group=find(".reference-picker"),filter=find("#reference-filter"),only=find("#reference-selected");
  const choose=i=>find('.resource-picks select[name="resource.Weights'+String(i).padStart(2,"0")+'"]');
  assert.equal(await all.count(),64);
  assert.equal(await fields.count(),64);
  assert(!(await group.textContent()).includes("/fixture/"));
  await choose(0).selectOption("dataset");
  await filter.fill("wEiGhTs63");
  await filter.press("Enter");
  assert.equal(await fields.count(),1);
  await choose(63).selectOption("model");
  assert((await find("#reference-count").innerText()).includes("已选 2 / 8"));
  assert((await find("#reference-count").innerText()).includes("1 个已选项未显示"));
  await button("inspect-form").click();
  await ready("#input-check h3");
  assert.deepEqual(last("check-settings").settings.references,
    [{kind:"dataset",name:"Weights00"},{kind:"model",name:"Weights63"}]);
  await filter.fill("no-such-resource");
  assert(await find("#no-reference-match").isVisible());
  assert(await find("#input-check").isVisible());
  await filter.fill("");
  await only.check();
  assert.equal(await fields.count(),2);
  await screen("resources",group);
  await page.setViewportSize(phone);
  await screen("phone-resources",group);
  await page.setViewportSize(desktop);
  await only.uncheck();
  for (let i=1;i<=7;i++) await choose(i).selectOption("model");
  assert((await find("#reference-count").innerText()).includes("请减少 1 项"));
  await filter.fill("Weights63");
  await button("inspect-form").click();
  await ready("#input-check [data-value=references]");
  assert.equal(last("check-settings").settings.references.length,9);
  await find("#input-check [data-value=references]").click();
  await idle();
  assert(await filter.evaluate(e=>document.activeElement===e));
  await filter.fill("");
  await choose(7).selectOption("");
  assert((await find("#reference-count").innerText()).includes("已选 8 / 8"));
  await button("inspect-form").click();
  await ready("#input-check h3");
  assert.equal(last("check-settings").settings.references.length,8);
  assert((await find("#input-check h3").innerText()).includes("核对通过"));
  assert.equal(count("approve"),0);
  for (let i of [0,1,2,3,4,5,6,63]) await choose(i).selectOption("");
  assert((await find("#reference-count").innerText()).includes("已选 0 / 8"));
}

let digest;
async function seedReview({parent,snapshot,confirm,argv}) {
  step("offline draft, file review and matrix form");
  await find('.nav-item[href="#queue"]').click();
  await ready('main [href="#matrix"]');
  await find('main [href="#matrix"]').click();
  await ready("#matrix-search");
  await find('main [href="#queue/drafts"]').press("Enter");
  await ready(".queue-item");
  await button("load-plan").click();
  await ready('#preview [href="#matrix/from-'+parent+'"]');
  assert(await button("variants").isVisible());
  await find('#preview [href="#matrix/from-'+parent+'"]').press("Enter");
  await ready("#matrix-form");
  assert((await find(".matrix-base").textContent()).includes(snapshot));
  await button("plan-files").click();
  await find("#dialog[open]").waitFor();
  assert.deepEqual(last("snapshot"),{plan:parent});
  await close();
  step("reject stale argument evidence, then select two positions from the original snapshot");
  assert.equal(count("argument-review"),0);
  intercept={action:"argument-review",send:async route=>{
    const response=await route.fetch();
    const packet=await response.json();
    packet.result.rows[0].line=33;
    await route.fulfill({response,json:packet});
  }};
  await button("argument-review").click();
  await ready("#argument-result [role=alert]");
  assert.equal(await find("[data-action=argument-apply]").count(),0);
  await inspectArguments(parent,confirm,"arguments");
  await choose(3);
  assert.equal(await input("axis").inputValue(),"seed");
  assert.equal(await input("unit_position").inputValue(),"4");
  await input("units").fill("0\n17");
  await input("values").fill("1e-3\n3e-4");
  await screen("editor");
  step("rejected numeric aliases, zero, private labels and invalid positions");
  await invalid("values","1e-3\n0.001");
  await invalid("values","0\n1");
  await invalid("values","worker\nmodel","PRIVATE_INPUT");
  await input("values").fill("1e-3\n3e-4");
  await invalid("units","0\n017");
  await input("units").fill("0\n17");
  await input("unit_position").selectOption("2");
  await preview();
  await ready("#matrix-result [role=alert]");
  await input("unit_position").selectOption("4");
  assert.equal(await find("#matrix-result [role=alert]").count(),0);
  step("edit while the real preview response is in flight");
  let release,received;
  const delay=new Promise(resolve=>{release=resolve;});
  const request=new Promise(resolve=>{received=resolve;});
  intercept={action:"matrix-preview",send:async route=>{
    const response=await route.fetch();
    received();
    await delay;
    return route.fulfill({response});
  }};
  await preview();
  await bounded(request,15000);
  const spec={values:["1.123456789012345678901234567890","1e-100"],axis:"seed",
    units:["0","17"],position:2,unit_position:4};
  await input("values").fill(spec.values.join("\n")+"\n");
  release();
  await idle();
  assert.equal(await rows().count(),0);
  step("reject an intercepted incomplete response before displaying any members");
  intercept={action:"matrix-preview",send:async route=>{
    const response=await route.fetch();
    const packet=await response.json();
    packet.result.rows.pop();
    await route.fulfill({response,json:packet});
  }};
  await preview();
  await ready("#matrix-result [role=alert]");
  assert((await find("#matrix-result").innerText()).includes("MATRIX_HISTORY"));
  assert.equal(await rows().count(),0);
  assert.equal(await find('[data-action="matrix-save"]').count(),0);
  await preview();
  digest=await checkPreview(parent,confirm,argv,spec);
  await choose(5);
  assert.equal(await input("axis").inputValue(),"fold");
  assert.equal(await input("unit_position").inputValue(),"6");
  assert.equal(await input("values").inputValue(),spec.values.join("\n")+"\n");
  assert.equal(await input("units").inputValue(),spec.units.join("\n"));
  assert.equal(await rows().count(),0);
  assert.equal(await find("[data-action=matrix-save]").count(),0);
  await choose(3);
  await preview();
  assert.equal(await checkPreview(parent,confirm,argv,spec),digest);
  await row(1).locator("summary").press("Enter");
  await screen("review",row(1));
  await button("matrix-save").press("Enter");
  assert(await approving().isDisabled());
  await close();
  assert.equal(count("matrix-save"),0);
  await input("units").fill("0\n17\n");
  assert.equal(await rows().count(),0);
  await button("reload").click();
  await idle();
  assert.equal(await input("units").inputValue(),"0\n17\n");
  await preview();
  assert.equal(await checkPreview(parent,confirm,argv,spec),digest);
  assert.equal(await advance("preview"),"untouched");
  step("save exactly four drafts under the original frozen source");
  await button("matrix-save").press("Enter");
  await submit();
  await ready('.matrix-row [data-action="replan"]');
  assert.deepEqual(last("matrix-save"),{...last("matrix-preview"),review:digest});
  assert.equal(new URL(page.url()).hash,"#matrix/"+digest);
  assert.equal(count("matrix-save"),1);
  assert.equal(await advance(digest),"saved");
  assert.equal(await rows().count(),4);
  assert.equal(await find('[data-action="launch"]').count(),0);
  await screen("members");
}

async function savedChain({argv}) {
  step("member links, withdrawal and two successive reassessments");
  await find('.page-heading [href="#queue"]').click();
  await ready('.queue-meta [href="#matrix/'+digest+'"]');
  assert.equal(await find('.queue-meta [href="#matrix/'+digest+'"]').count(),4);
  await find('.queue-meta [href="#matrix/'+digest+'"]').first().press("Enter");
  await ready(".matrix-row");
  await button("load-plan",row(1)).click();
  await ready('#preview [href="#matrix/'+digest+'"]');
  assert((await find("#experiment textarea[name=argv]").inputValue()).includes(argv.at(-1)));
  await find('#preview [href="#matrix/'+digest+'"]').click();
  await ready(".matrix-row");
  await button("withdraw",row(2)).click();
  await close();
  assert.equal(count("withdraw"),0);
  await button("withdraw",row(2)).click();
  await approving().press("Enter");
  await ready('.matrix-row .state[title="WITHDRAWN"]');
  assert.equal(count("withdraw"),1);
  assert.equal(await row(2).locator('[data-action="replan"]').count(),0);
  for (let n=0;n<2;n++) {
    await button("replan",row(1)).click();
    await approving().press("Enter");
    await ready("#preview [data-action=launch]");
    assert.equal(count("replan"),n+1);
    assert.equal(count("approve"),0);
    assert.equal(await find('#preview [href="#matrix/'+digest+'"]').count(),0);
    if (n===0) {
      await find(".matrix-back").press("Enter");
      await ready('.matrix-row .state[title="REPLANNED"]');
    }
  }
  step("only one exact launch review, real approval against the synthetic peer");
  const plan=await advance("replanned");
  await button("launch").click();
  await approving().waitFor();
  assert.deepEqual(last("review"),{operation:"launch",params:plan});
  assert((await find("#dialog").innerText()).includes("单次授权"));
  await submit();
  await ready('.nav-item[href="#runs"][aria-current="page"]');
  const linked=await advance("submitted");
  assert.equal(new URL(page.url()).hash,"#detail/"+linked.run);
  assert.equal(count("approve"),1);
  await find(".matrix-back").press("Enter");
  await ready('.matrix-line [href="#detail/'+linked.run+'/overview"]');
  await find('.matrix-line [href="#detail/'+linked.run+'/overview"]').press("Enter");
  await ready(".matrix-back");
  assert.equal(await find(".matrix-back").getAttribute("href"),"#matrix/"+digest);
  await find('.nav-item[href="#queue"]').click();
  await ready('main [href="#matrix"]');
  await find('main [href="#matrix"]').click();
  await ready("#matrix-search");
  await lookup("0".repeat(64));
  await ready(".research-matrix [role=alert]");
  assert((await find("main").innerText()).includes("UNKNOWN_MATRIX"));
  await lookup(digest);
  await ready('.matrix-line [href="#detail/'+linked.run+'/overview"]');
  assert((await row(1).textContent()).includes(linked.attempt));
  assert.equal(await row(1).locator(".state").getAttribute("title"),linked.phase);
  assert.equal(await row(1).locator('[data-action="withdraw"]').count(),0);
  step("stale member changed by a separate local writer");
  assert.equal(await advance("stale"),"changed");
  await button("replan",row(3)).press("Enter");
  await ready(".research-matrix [role=alert]");
  assert((await find("main").innerText()).includes("MATRIX_MEMBER"));
  assert.equal(count("replan"),2);
  await lookup(digest);
  await ready(".matrix-row");
  assert.equal(await find('.matrix-row .state[title="WITHDRAWN"]').count(),2);
}

async function foldRecovery({parent,confirm,argv}) {
  step("390 px dark fold matrix, 16 members, keyboard review");
  await page.setViewportSize(phone);
  await page.locator("#menu-open").click();
  await button("theme",find(".nav-foot")).click();
  await page.keyboard.press("Escape");
  assert.equal(await find("html").getAttribute("data-theme"),"dark");
  await row(1).locator("summary").press("Enter");
  await screen("phone-history",row(1));
  await find('.page-heading [href="#queue"]').click();
  await ready('main [href="#matrix/from-'+parent+'"]');
  await find('main [href="#matrix/from-'+parent+'"]').press("Enter");
  await ready("#matrix-form");
  const spec={values:["A","a","Adam_2","2E+1"],axis:"fold",
    units:["999999","17","9","0"],position:2,unit_position:6};
  await inspectArguments(parent,confirm,"phone-arguments");
  await choose(5);
  assert.equal(await input("axis").inputValue(),"fold");
  assert.equal(await input("unit_position").inputValue(),"6");
  await input("values").fill(spec.values.join("\n"));
  await input("units").fill(spec.units.join("\n"));
  await screen("phone-editor",input("values"));
  await preview();
  const key=await checkPreview(parent,confirm,argv,spec);
  await screen("phone-review");
  await button("matrix-save").press("Enter");
  await screen("phone-dialog");
  await page.evaluate(()=>{location.hash="#matrix";});
  await ready("#matrix-search");
  assert.equal(count("matrix-save"),1);
  await page.goBack();
  await ready("#matrix-form");
  await input("position").selectOption("2");
  await input("unit_position").selectOption("6");
  await input("values").fill(spec.values.join("\n"));
  await input("axis").selectOption("fold");
  await input("units").fill(spec.units.join("\n"));
  await preview();
  assert.equal(await checkPreview(parent,confirm,argv,spec),key);
  step("drop a real save receipt after commit, reload by digest without resending");
  let committed=false;
  intercept={action:"matrix-save",send:async route=>{
    const response=await route.fetch();
    committed=response.ok() && (await response.json()).result?.saved;
    await route.abort();
  }};
  await button("matrix-save").press("Enter");
  await submit();
  await ready(".research-matrix [role=alert]");
  assert(committed);
  assert((await find("main").innerText()).includes("MATRIX_UNCERTAIN"));
  assert((await find("main").innerText()).includes(key));
  assert.equal(await find('[data-action="matrix-save"]').count(),0);
  await screen("phone-uncertain");
  assert.equal(count("matrix-save"),2);
  const marker=calls.length;
  await page.reload();
  await ready(".matrix-row");
  assert.equal(await rows().count(),16);
  assert.deepEqual(calls.slice(marker).map(c=>c.action),["index","matrix-view"]);
  assert.deepEqual(last("matrix-view"),{matrix:key});
  assert.equal(await advance(key),"checked");
  await screen("phone-members",row(12));
  await page.setViewportSize(desktop);
  await button("load-plan",row(1)).click();
  await ready('#preview [href="#matrix/'+key+'"]');
  assert.equal(count("approve"),1);
  assert.equal(count("matrix-save"),2);
}

try {
  const data=await advance();
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM,
    args:["--disable-background-networking","--disable-component-update"]});
  console.log("Chromium %s",browser.version());
  page=await launch(data);
  await verifyLargeDirectoryForm();
  await seedReview(data);
  await savedChain(data);
  await foldRecovery(data);
  await page.close();
  await browser.close();
  browser=null;
  child.stdin.end("done\n");
  assert.equal(await bounded(exit,15000),0);
  assert.equal(errors,0);
  console.log("Research matrix passed · %s · real loopback, disposable synthetic transport · 1440 and 390 px.",
    wheel?"wheel":"source");
} catch (err) {
  const lines=Array.from(String(err.stack || "").matchAll(/check-research-matrix\.mjs:(\d+)/g),m=>m[1]);
  console.error("Failed during %s (%s) · script %s · fixture %s",stage,err.name,lines.join(","),fixtureLines.join(","));
  process.exitCode=1;
} finally {
  if (browser) await browser.close().catch(()=>{});
  if (!child.stdin.writableEnded) child.stdin.end();
  await bounded(exit,5000).catch(()=>child.kill());
}
