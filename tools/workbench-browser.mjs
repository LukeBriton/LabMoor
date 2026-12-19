/** Chromium exercises the actual API against a disposable transport fixture, never the user's inventory. */
import {strict as assert} from "node:assert";
import {spawn} from "node:child_process";
import {createInterface} from "node:readline";
import {existsSync} from "node:fs";
import {join} from "node:path";
import {chromium} from "playwright-core";

const dev=process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/p00q-dev/bin/python";
const python=process.env.LABMOOR_TEST_PYTHON || (existsSync(dev)?dev:"python");
const controller=spawn(python,["-I","-B","tests/browser_fixture.py"],{
  stdio:["pipe","pipe","pipe"],windowsHide:true
});
const lines=createInterface({input:controller.stdout})[Symbol.asyncIterator]();
const executablePath=process.env.LABMOOR_CHROMIUM;
let browser;
let step="start";
const before=Date.now();
function stage(value) {
  step=value;
  console.log("Browser test · %s at %d ms",value,Date.now()-before);
}
const errors=[];
const shots=process.env.LABMOOR_TEST_SHOTS;
async function inspect(page,key) {
  if(shots && page && !page.isClosed()) await page.screenshot({path:join(shots,key+".png"),fullPage:true,timeout:5000});
}
controller.stderr.on("data",()=>errors.push("fixture"));
const exit=new Promise(resolve=>controller.on("exit",resolve));
async function paired() {
  stage("read local test page");
  const {value}=await lines.next();
  assert(value?.startsWith("file:"));
  stage("new page");
  const page=await browser.newPage({viewport:{width:1440,height:960},locale:"zh-CN"});
  page.setDefaultTimeout(11500);
  page.on("pageerror",()=>errors.push("page"));
  page.on("dialog",async d=>{ errors.push("unexpected dialog"); await d.dismiss(); });
  page.on("console",message=>{ if(message.type()==="error") errors.push("console"); });
  stage("pair");
  await page.goto(value,{waitUntil:"commit"});
  await page.locator("main").waitFor();
  assert(!page.url().includes("pair="));
  return page;
}
const click=(page,id)=>page.locator('button[data-action="'+id+'"]:visible').first().click();
const title=(page,name)=>page.getByRole("heading",{level:1,name,exact:true}).waitFor();
async function approve(page,strong=false) {
  await page.locator("dialog[open]").waitFor();
  if (strong) {
    assert(await page.locator("#dialog-approve").isDisabled());
    await page.locator("#acknowledge").check();
  }
  await page.locator("#dialog-approve").click();
  await page.locator("#shell:not([aria-busy])").waitFor();
}
async function width(page) {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
}
async function missingBindings(page) {
  const refused=await page.evaluate(async()=>{
    const {compose,readForm,initial}=await import("/compose.js");
    const {mount}=await import("/common.js");
    const {call}=await import("/api.js");
    const data=await call("index",{});
    const draft=initial(data);
    const settings=[
      {environment:"gone"}, {files:["gone.py"]}, {entry:"gone.py"}, {project:"gone"},
      {gpu_count:1,gpu_uuid:"gone"}, {hosts:["gone"]}, {preferred_host:"gone"},
      {references:[{kind:"model",name:"gone"}]}
    ];
    return settings.map(overrides=>{
      const wrap=document.createElement("div");
      mount(wrap,compose(data,{...draft,...overrides},null,null));
      try { readForm(wrap.querySelector("form"),true); }
      catch (error) { return error.code; }
      return "unexpected";
    });
  });
  assert.deepEqual(refused,Array(8).fill("MISSING_BINDING"));
}
try {
  browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
  stage("browser open");
  let page=await paired();
  await title(page,"工作台总览");
  await missingBindings(page);
  await inspect(page,"home");
  await width(page);
  await page.locator('.nav-item[href="#nodes"]').click();
  await title(page,"节点与环境");
  await page.getByText("部署记录",{exact:true}).waitFor();
  stage("project");
  await page.locator('.nav-item[href="#projects"]').click();
  await title(page,"项目");
  await click(page,"new-project");
  await title(page,"新建实验");
  await page.locator('[name="argv"]').fill("$(exit 4) ; 'safe'\na b");
  await page.locator('[name="outputs"]').fill("metrics.json");
  await page.locator('[name="checkpoints"]').fill("epoch.pt");
  stage("preview");
  await page.locator('#preview button[type="submit"]').click();
  await page.locator('#preview [data-action="launch"]:enabled').waitFor();
  await inspect(page,"new");
  await page.locator('[name="seconds"]').fill("70");
  assert.equal(await page.locator('#preview [data-action="launch"]').count(),0);
  await page.locator('#preview button[type="submit"]').click();
  await page.locator('#preview [data-action="launch"]:enabled').waitFor();
  await click(page,"launch");
  await page.locator("#dialog-close").click();
  await page.locator("dialog").waitFor({state:"hidden"});
  stage("launch");
  await click(page,"launch");
  await page.locator("dialog[open]").waitFor();
  await inspect(page,"decision");
  await approve(page,true);
  stage("record");
  await title(page,"实验详情");
  const old=page.url().split("#")[1];
  assert(old.startsWith("detail/"));
  await page.close();
  controller.stdin.write("continue\n");
  stage("reopen");
  page=await paired();
  await page.locator("a.run-link").first().click();
  await title(page,"实验详情");
  assert.equal(page.url().split("#")[1],old);
  await click(page,"status");
  await approve(page);
  stage("logs");
  await page.locator('.tabs a[href$="/logs"]').click();
  await page.locator("#log-text").waitFor();
  await click(page,"logs");
  await approve(page);
  assert(!(await page.locator("#log-text").innerText()).includes("script"));
  await page.locator("#log-query").fill("0.3");
  assert((await page.locator("#log-text").innerText()).includes("0.3"));
  stage("follow logs");
  await click(page,"follow");
  await page.getByText(/180 秒内最多 12 轮/).waitFor();
  await approve(page);
  await page.locator('#transfer [role="status"]').filter({hasText:"1 / 12"}).waitFor();
  await page.locator("#shell:not([aria-busy])").waitFor();
  assert.equal(await page.locator("#log-query").inputValue(),"0.3");
  await inspect(page,"follow");
  await click(page,"stop-transfer");
  await page.locator("#transfer").waitFor({state:"hidden"});
  await page.locator('.tabs a[href$="/overview"]').click();
  await page.locator("svg.curve").first().waitFor();
  await inspect(page,"record");
  stage("cancel");
  await click(page,"cancel");
  await approve(page,true);
  await page.getByText("已请求取消",{exact:true}).first().waitFor();
  assert(await page.locator('[data-action="cancel"]').isDisabled());
  await page.close();
  controller.stdin.write("continue\n");
  stage("collect");
  page=await paired();
  await page.locator("a.run-link").first().click();
  await title(page,"实验详情");
  await page.locator('.tabs a[href$="/outputs"]').click();
  await page.locator('input[value="stdout"]').check();
  await page.locator('input[value="metrics.json"]').check();
  assert(await page.locator('input[value="epoch.pt"]').isDisabled());
  await click(page,"collect");
  await page.getByText(/180 秒内最多 16 轮/).waitFor();
  await approve(page);
  await page.getByText("完整核验",{exact:true}).nth(1).waitFor();
  await inspect(page,"results");
  stage("offline log history");
  await page.locator('.tabs a[href$="/logs"]').click();
  await page.locator("#log-text").waitFor();
  await click(page,"log-older");
  await page.getByText(/历史片段 · 截至/).waitFor();
  await page.locator("#log-query").fill("7042");
  assert(!(await page.locator("#log-text").innerText()).includes("7042"));
  await click(page,"log-find");
  await page.getByText("step 7042",{exact:true}).waitFor();
  await inspect(page,"log-page");
  await click(page,"log-newer");
  await page.getByText("没有匹配的可展示行。",{exact:true}).waitFor();
  await click(page,"log-latest");
  await page.getByText(/最新片段 · 截至/).waitFor();
  assert(await page.locator('[data-action="log-newer"]').isDisabled());
  await page.locator("#log-query").fill("");
  assert((await page.locator("#log-text").innerText()).includes("step 4"));
  stage("template");
  await click(page,"save-template");
  assert.equal(await page.locator("#recipe-mode").inputValue(),"frozen");
  await page.locator("#recipe-label").fill("试验基线 01");
  await approve(page);
  await click(page,"duplicate");
  await title(page,"新建实验");
  assert.equal(await page.locator("[name=sourceMode]").inputValue(),"frozen");
  assert(await page.locator("[name=files]").first().isDisabled());
  await page.locator("[name=sourceMode]").selectOption("current");
  assert(await page.locator("[name=files]").first().isEnabled());
  await page.locator(".nav-item[href='#projects']").click();
  await page.locator(".recipe-name").filter({hasText:"试验基线 01"}).waitFor();
  await inspect(page,"templates");
  await click(page,"template-state");
  await page.locator(".archive summary").click();
  await click(page,"template-state");
  await page.locator(".archive").waitFor({state:"detached"});
  await click(page,"use-template");
  await title(page,"新建实验");
  assert.equal(await page.locator("[name=argv]").inputValue(),"$(exit 4) ; 'safe'\na b");
  assert.equal(await page.locator("[name=sourceMode]").inputValue(),"frozen");
  await page.locator('#preview button[type="submit"]').click();
  await page.getByText(/源码一致 · 输入一致/).first().waitFor();
  await inspect(page,"frozen");
  stage("literal variants");
  await click(page,"variants");
  assert.equal(await page.locator("#variation-slot").inputValue(),"2");
  await page.locator("#variation-values").fill("100\nx y <b>two</b>\n-0.2");
  await inspect(page,"variants");
  await approve(page);
  await title(page,"实验记录");
  await page.locator(".variant-tag").nth(2).waitFor();
  assert.equal(await page.locator(".variant-tag").count(),3);
  assert.equal(await page.locator(".variant-tag b").count(),0);
  await inspect(page,"queue");
  const choice=page.locator(".queue-item").filter({hasText:"x y <b>two</b>"});
  await choice.locator('[data-action="load-plan"]').click();
  await title(page,"新建实验");
  assert.equal(await page.locator("[name=argv]").inputValue(),"$(exit 4) ; 'safe'\nx y <b>two</b>");
  await click(page,"launch");
  await page.getByText("参数变体",{exact:true}).last().waitFor();
  await page.locator("#dialog-close").click();
  await page.locator("dialog").waitFor({state:"hidden"});
  stage("responsive");
  await page.setViewportSize({width:390,height:844});
  await width(page);
  await page.locator("#menu-open").click();
  await page.locator('.nav-item[href="#home"]').click();
  await title(page,"工作台总览");
  await width(page);
  await page.keyboard.press("n");
  await title(page,"新建实验");
  await width(page);
  await click(page,"use-template");
  await page.locator("#shell:not([aria-busy])").waitFor();
  assert.equal(await page.locator("[name=argv]").inputValue(),"$(exit 4) ; 'safe'\na b");
  await inspect(page,"mobile-templates");
  await width(page);
  await page.close();
  controller.stdin.write("continue\n");
  stage("saved template and working file drift");
  page=await paired();
  await page.keyboard.press("n");
  await title(page,"新建实验");
  await click(page,"use-template");
  await page.locator("[name=sourceMode]").waitFor();
  await page.locator('#preview button[type="submit"]').click();
  await page.locator("#preview").getByText(/源码一致 · 输入一致/).waitFor();
  await page.locator("[name=sourceMode]").selectOption("current");
  await page.locator('#preview button[type="submit"]').click();
  await page.locator("#preview").getByText(/源码已变化 · 输入已变化/).waitFor();
  stage("review ages in place");
  await click(page,"launch");
  await page.locator("#acknowledge").check();
  assert(await page.locator("#dialog-approve").isEnabled());
  await page.getByText("已过期，请返回核对",{exact:true}).waitFor({timeout:16000});
  await page.locator("#acknowledge").uncheck();
  await page.locator("#acknowledge").check();
  assert(await page.locator("#dialog-approve").isDisabled());
  await page.locator("#dialog-close").click();
  await page.locator('#preview .state[title="STALE"]').waitFor();
  assert(await page.locator('[data-action="launch"]').isDisabled());
  assert.equal(await page.locator("[name=argv]").inputValue(),"$(exit 4) ; 'safe'\na b");
  await inspect(page,"expired");
  await page.close();
  controller.stdin.write("continue\n");
  assert.equal((await lines.next()).value,"isolated-browser-ok");
  assert.equal(await exit,0);
  assert.deepEqual(errors,[]);
  console.log("Chromium %s. Isolated browser workflow and mobile widths passed.",browser.version());
} catch (err) {
  console.error("Test source lines",err.stack?.match(/workbench-browser\.mjs:\d+/g));
  await inspect(browser?.contexts().at(-1)?.pages().at(-1),"failure").catch(()=>{});
  console.error("Isolated browser check failed at %s (%s). Issues: %s",step,err.name,errors.join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  controller.stdin.end();
  if (controller.exitCode===null) await exit;
}
