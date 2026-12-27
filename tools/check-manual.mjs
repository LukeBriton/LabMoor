/** Check the static manual in a disposable Unicode directory with networking and JS disabled.
 * LABMOOR_TEST_PYTHON=/absolute/path/to/python node tools/check-manual.mjs --source
 * node tools/check-manual.mjs --kit /absolute/path/to/unpacked/kit
 */
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {copyFileSync,existsSync,mkdirSync,mkdtempSync,readFileSync,readdirSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

const source=process.argv[2]==="--source";
const kit=process.argv[3];
assert(source?process.argv.length===3:
  process.argv.length===4 && process.argv[2]==="--kit" && isAbsolute(kit));
const samples=["metrics.synthetic.csv","metrics.candidate.synthetic.csv","trainer.synthetic.json",
  "lightning.synthetic.csv"];
const folder=source?resolve("docs"):kit;
const names=readdirSync(folder).filter(name=>/^(?:2[7-9]|[3-9]\d)-[a-z0-9-]+\.md$/.test(name)).sort();
const guides=names.map(name=>join(folder,name));
const shots=process.env.LABMOOR_TEST_SHOTS;
assert(!shots || (isAbsolute(shots) && existsSync(shots)));
const base=mkdtempSync(join(tmpdir(),"lm-manual-"));
const target=join(base,"离线手册 & 测试 #1");
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,
  TEMP:base,TMP:base,TMPDIR:base,LC_ALL:"C.UTF-8"});
const url=file=>pathToFileURL(join(target,file)).href;
const allowed=[...samples,"Manual.html","START-HERE.html"];
const read=path=>readFileSync(path,"utf8").replaceAll("\r\n","\n");
const problems=[];
let browser,page,stage="prepare";

function prepare() {
  mkdirSync(target);
  assert(guides.length>=11);
  if (!source) {
    for (const file of allowed) copyFileSync(join(kit,file),join(target,file));
    return;
  }
  const python=process.env.LABMOOR_TEST_PYTHON ||
    resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python");
  assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to a local interpreter.");
  copyFileSync("tools/candidate-start.html",join(target,"START-HERE.html"));
  for (const name of samples) copyFileSync(join("examples",name),join(target,name));
  const result=spawnSync(python,["-I","-B","-X","utf8","-c",`
import runpy, sys
from pathlib import Path
tool, target, *guides = map(Path, sys.argv[1:])
render = runpy.run_path(str(tool))["render"]
data = render(guides, sorted(target.glob("*.synthetic.*")))
(target / "Manual.html").write_bytes(data)
`,resolve("tools/offline-manual.py"),target,...guides],
  {cwd:base,env,windowsHide:true,timeout:15000,stdio:["ignore","pipe","pipe"]});
  assert.equal(result.status,0);
}

function examples() {
  const expected=[];
  for (const guide of guides) {
    for (const m of read(guide).matchAll(/^( {0,3})```[^\n]*\n([\s\S]*?)^\1```[ \t]*$/gm)) {
      expected.push(m[2].split("\n").map(row=>row.startsWith(m[1])?row.slice(m[1].length):row).join("\n"));
    }
  }
  assert(expected.length>=52);
  return expected;
}

async function capture(name) {
  const overflow=await page.evaluate(()=>[document.documentElement,
    ...document.querySelectorAll("article,pre,.intro,#contents,#samples")]
    .filter(el=>el.scrollWidth>el.clientWidth+1).map(el=>el.tagName));
  assert.deepEqual(overflow,[]);
  if (shots) await page.screenshot({path:join(shots,"manual-"+name+".png"),animations:"disabled"});
}
async function anchor(fragment) {
  assert.equal(decodeURIComponent(new URL(page.url()).hash),"#"+fragment);
  assert(await page.evaluate(id=>{
    const rect=document.getElementById(id).getBoundingClientRect();
    const bar=document.querySelector(".bar").getBoundingClientRect();
    return rect.top>=bar.bottom-1 && rect.top<innerHeight;
  },fragment));
}

async function checkDocument() {
  stage="offline static structure and code";
  await page.goto(url("Manual.html"),{waitUntil:"load"});
  assert.equal(await page.locator("article").count(),guides.length);
  assert.equal(await page.locator("#contents a").count(),guides.length);
  assert.equal(await page.locator('script,iframe,link,object,form,base,[src],[style]').count(),0);
  assert(await page.locator("table").count()>=15);
  assert.equal(await page.locator(".bar").evaluate(el=>getComputedStyle(el).position),"sticky");
  const record=await page.evaluate(()=>{
    const ids=[...document.querySelectorAll("[id]")].map(el=>el.id);
    const hrefs=[...document.links].map(a=>a.getAttribute("href"));
    return {ids,hrefs};
  });
  assert.equal(new Set(record.ids).size,record.ids.length);
  for (const ref of record.hrefs) {
    assert(ref.startsWith("#")?record.ids.includes(ref.slice(1)):
      ref==="START-HERE.html" || samples.includes(ref));
  }
  assert(names.every(name=>record.hrefs.includes("#chapter-"+name.split("-")[0])));
  const expected=examples(),actual=await page.locator("pre code").allTextContents();
  assert.equal(actual.length,expected.length);
  for (const [i,code] of expected.entries()) assert.equal(actual[i],code);
  const copied=await page.locator("pre code").evaluateAll(blocks=>blocks.map(el=>{
    const range=document.createRange();
    range.selectNodeContents(el);
    const selection=getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    return selection.toString();
  }));
  assert.deepEqual(copied,expected);
  await page.evaluate(()=>getSelection().removeAllRanges());
  for (const sample of samples) {
    const digest=createHash("sha256").update(readFileSync(join(target,sample))).digest("hex");
    assert(record.hrefs.includes(sample));
    assert((await page.locator("#samples").innerText()).includes(digest));
  }
  console.log("Read %d chapters, %d code blocks and %d static links.",guides.length,expected.length,record.hrefs.length);
}

async function navigate() {
  stage="keyboard and cross-chapter links";
  await page.reload();
  await capture("desktop");
  await page.keyboard.press("Tab");
  assert(await page.locator("a.skip").evaluate(el=>el===document.activeElement));
  await page.keyboard.press("Enter");
  await anchor("chapter-27");
  await page.locator('#chapter-27 .topics a[href="#chapter-27-快速试用"]').click();
  await anchor("chapter-27-快速试用");
  await capture("code");
  await page.locator('#contents a[href="#chapter-35"]').click();
  await anchor("chapter-35");
  await page.locator('#chapter-35 a[href="#chapter-27-独立-cli"]').click();
  await anchor("chapter-27-独立-cli");
  await page.locator('#contents a[href="#chapter-44"]').click();
  await anchor("chapter-44");
  assert.equal(await page.locator('#chapter-44 a[download][href="lightning.synthetic.csv"]').count(),1);
  await page.locator('#chapter-44 .topics a[href="#chapter-44-从曲线查回原件"]').click();
  await anchor("chapter-44-从曲线查回原件");
  await page.locator('#contents a[href="#chapter-45"]').click();
  await anchor("chapter-45");
  await page.locator('#chapter-45 .topics a[href="#chapter-45-回查矩阵和处理缺项"]').click();
  await anchor("chapter-45-回查矩阵和处理缺项");
  await page.locator('#chapter-45 a[href="#chapter-39-如何阅读"]').click();
  await anchor("chapter-39-如何阅读");
  await page.locator('#contents a[href="#chapter-54"]').click();
  await anchor("chapter-54");
  await page.locator('#chapter-54 .topics a[href="#chapter-54-增加已登记目录"]').click();
  await anchor("chapter-54-增加已登记目录");
  await page.locator('#chapter-54 a[href="#chapter-53"]').click();
  await anchor("chapter-53");
  await page.locator('#contents a[href="#chapter-53"]').click();
  await anchor("chapter-53");
  await page.locator('#chapter-53 .topics a[href="#chapter-53-核对冻结入口"]').click();
  await anchor("chapter-53-核对冻结入口");
  await page.locator('#chapter-53 a[href="#chapter-45"]').click();
  await anchor("chapter-45");
  await page.locator('#contents a[href="#chapter-52"]').click();
  await anchor("chapter-52");
  await page.locator('#chapter-52 .topics a[href="#chapter-52-先启动再记住"]').click();
  await anchor("chapter-52-先启动再记住");
  await page.locator('#chapter-52 a[href="#chapter-51"]').click();
  await anchor("chapter-51");
  await page.locator('#contents a[href="#chapter-51"]').click();
  await anchor("chapter-51");
  await page.locator('#chapter-51 .topics a[href="#chapter-51-启动后台"]').click();
  await anchor("chapter-51-启动后台");
  await page.locator('#chapter-51 a[href="#chapter-49"]').click();
  await anchor("chapter-49");
  await page.locator('#contents a[href="#chapter-50"]').click();
  await anchor("chapter-50");
  await page.locator('#chapter-50 .topics a[href="#chapter-50-从历史行转换"]').click();
  await anchor("chapter-50-从历史行转换");
  await page.locator('#chapter-50 a[href="#chapter-44"]').click();
  await anchor("chapter-44");
  await page.locator('#contents a[href="#chapter-49"]').click();
  await anchor("chapter-49");
  await page.locator('#chapter-49 .topics a[href="#chapter-49-一次配对与返回"]').click();
  await anchor("chapter-49-一次配对与返回");
  await page.locator('#chapter-49 a[href="#chapter-27"]').click();
  await anchor("chapter-27");
  await page.locator('#contents a[href="#chapter-48"]').click();
  await anchor("chapter-48");
  await page.locator('#chapter-48 .topics a[href="#chapter-48-复核旧报告"]').click();
  await anchor("chapter-48-复核旧报告");
  await page.locator('#chapter-48 a[href="#chapter-42"]').click();
  await anchor("chapter-42");
  await page.locator('#contents a[href="#chapter-47"]').click();
  await anchor("chapter-47");
  await page.locator('#chapter-47 .topics a[href="#chapter-47-处理缺项"]').click();
  await anchor("chapter-47-处理缺项");
  await page.locator('#chapter-47 a[href="#chapter-40"]').click();
  await anchor("chapter-40");
  await page.locator('#contents a[href="#chapter-46"]').click();
  await anchor("chapter-46");
  await page.locator('#chapter-46 .topics a[href="#chapter-46-从曲线回查事件帧"]').click();
  await anchor("chapter-46-从曲线回查事件帧");
  await page.locator('#chapter-46 a[href="#chapter-32-查看来源曲线与导出"]').click();
  await anchor("chapter-32-查看来源曲线与导出");
  await page.locator('.bar a[href="#samples"]').click();
  await anchor("samples");
  await capture("examples");
  await page.locator('#samples a[href="#contents"]').click();
  await anchor("contents");
}

async function layouts() {
  stage="narrow screens and dark mode";
  await page.setViewportSize({width:390,height:844});
  await page.goto(url("Manual.html"));
  await page.evaluate(()=>scrollTo(0,0));
  await capture("mobile");
  await page.locator('#contents a[href="#chapter-33"]').click();
  await anchor("chapter-33");
  const table=page.locator("#chapter-33 .table").first();
  await table.focus();
  await table.evaluate(el=>el.scrollIntoView({block:"center"}));
  await capture("table");
  await page.keyboard.press("ArrowRight");
  for (let i=0;i<50 && !await table.evaluate(el=>el.scrollLeft>0);i++) {
    await new Promise(resolve=>setTimeout(resolve,25));
  }
  assert(await table.evaluate(el=>el===document.activeElement && el.scrollLeft>0));
  await page.emulateMedia({colorScheme:"dark"});
  await page.locator('.bar a[href="#contents"]').click();
  await page.locator('#contents a[href="#chapter-36"]').click();
  await anchor("chapter-36");
  assert(await page.locator("html").evaluate(el=>getComputedStyle(el).backgroundColor==="rgb(16, 28, 36)"));
  await capture("dark");
  await page.setViewportSize({width:320,height:740});
  await page.locator('#chapter-36 .topics a[href="#chapter-36-命令行复核"]').click();
  await anchor("chapter-36-命令行复核");
  await capture("small");
  stage="print flow";
  await page.setViewportSize({width:690,height:980});
  await page.emulateMedia({media:"print"});
  assert(await page.locator(".bar").isHidden());
  assert(await page.evaluate(()=>[...document.querySelectorAll(".table,pre")].every(el=>
    el.scrollWidth<=el.clientWidth+1 && getComputedStyle(el).overflow==="visible")));
  const data=await page.pdf({preferCSSPageSize:true});
  assert(data.subarray(0,5).toString()==="%PDF-" && data.length>10000);
  await page.emulateMedia({media:"screen",colorScheme:"light"});
  stage="return to local installation guide";
  await page.locator('a[href="START-HERE.html"]').click();
  await page.waitForURL(url("START-HERE.html"));
  await page.locator('a[href="Manual.html#chapter-54"]').click();
  await anchor("chapter-54");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-53"]').click();
  await anchor("chapter-53");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-52"]').click();
  await anchor("chapter-52");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-51"]').click();
  await anchor("chapter-51");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-50"]').click();
  await anchor("chapter-50");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-49"]').click();
  await anchor("chapter-49");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-48"]').click();
  await anchor("chapter-48");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-47"]').click();
  await anchor("chapter-47");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-46"]').click();
  await anchor("chapter-46");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-45"]').click();
  await anchor("chapter-45");
  await page.locator('a[href="START-HERE.html"]').click();
  await page.locator('a[href="Manual.html#chapter-44"]').click();
  await anchor("chapter-44");
  if (!source) {
    await page.locator('a[href="START-HERE.html"]').click();
    await page.locator('a[href="Manual.html#chapter-27"]').click();
    await anchor("chapter-27");
  }
}

try {
  prepare();
  stage="launch";
  browser=await chromium.launch({headless:true,env,executablePath:process.env.LABMOOR_CHROMIUM,
    args:["--disable-background-networking","--disable-component-update","--disable-sync"]});
  console.log("Chromium %s · %s",browser.version(),source?"source":"unpacked kit");
  const context=await browser.newContext({locale:"zh-CN",viewport:{width:1440,height:960},
    javaScriptEnabled:false,offline:true,serviceWorkers:"block",colorScheme:"light"});
  page=await context.newPage();
  page.setDefaultTimeout(10000);
  page.on("pageerror",()=>problems.push("page"));
  page.on("console",message=>{if (message.type()==="error") problems.push("console");});
  page.on("request",req=>{
    if (![url("Manual.html"),url("START-HERE.html")].includes(req.url().split("#")[0])) {
      problems.push("unexpected request");
    }
  });
  await context.route("**/*",route=>{
    const path=route.request().url().split("#")[0];
    return path===url("Manual.html") || path===url("START-HERE.html")?route.continue():route.abort();
  });
  await checkDocument();
  await navigate();
  await layouts();
  assert.deepEqual(problems,[]);
  console.log("Verified file-only navigation, selections, keyboard, dark mode, 320px, 390px and print.");
} catch (error) {
  console.error("Manual failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const lines=String(error.stack || "").matchAll(/check-manual\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(lines,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  rmSync(base,{recursive:true});
}
