/** Test actual Chromium profile restarts against both disposable loopback workbenches.
 * LABMOOR_TEST_PYTHON=/absolute/python node tools/check-browser-return.mjs --source
 * Use --require-wheel to check an existing candidate installation. No pytest required.
 * Optional LABMOOR_TEST_SHOTS points to a new empty local directory for synthetic UI views.
 */
import {strict as assert} from "node:assert";
import {spawn} from "node:child_process";
import {existsSync,lstatSync,mkdtempSync,readdirSync,realpathSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {basename,dirname,isAbsolute,join} from "node:path";
import {createInterface} from "node:readline";
import {fileURLToPath,pathToFileURL} from "node:url";

const repo=fileURLToPath(new URL("../",import.meta.url));
const mode=process.argv[2];
const shots=process.env.LABMOOR_TEST_SHOTS;
const desktop={width:1440,height:960},narrow={width:390,height:844};
if (shots && (!isAbsolute(shots) || /^[/\\]{2}/.test(shots) || !existsSync(shots) ||
    !lstatSync(shots).isDirectory())) {
  console.error("Use an existing local directory for LABMOOR_TEST_SHOTS.");
  process.exit(2);
}
const source=mode==="--source";
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  join(repo,".venv/p00q-dev",process.platform==="win32"?"Scripts/python.exe":"bin/python"):"");
if (process.argv.length!==3 || !(source || mode==="--require-wheel") ||
    !isAbsolute(python) || !existsSync(python) || process.env.PWDEBUG || process.env.DEBUG) {
  console.error("Select --source or --require-wheel with LABMOOR_TEST_PYTHON and no debug logging.");
  process.exit(2);
}

let stage="setup",errors=0,browserVersion;
const {chromium}=await import("playwright-core");
const temp=realpathSync(tmpdir());
const base=mkdtempSync(join(temp,"lm-return-"));
const original=lstatSync(base,{bigint:true});
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,
  TEMP:base,TMP:base,TMPDIR:base,LC_ALL:"C.UTF-8"});
const fixture=join(repo,"tests","browser_return_fixture.py");
const select='.nav-foot button[data-action="browser-session"]';
const panel='main .browser-panel';
const manage=panel+' button[data-action="browser-session"]';
const copy=panel+' button[data-action="browser-copy"]';
const delay=(8*3600+90)*1000;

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

async function serve(role,exercise) {
  stage=role+" fixture";
  const child=spawn(python,["-I","-B","-X","utf8",fixture,mode,role],
    {env,cwd:base,windowsHide:true,stdio:["pipe","pipe","pipe"]});
  const exited=new Promise(resolve=>{
    child.on("error",()=>resolve(2));
    child.on("close",resolve);
  });
  child.stderr.on("data",()=>errors++);
  child.stdin.on("error",()=>errors++);
  const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
  async function receive() {
    const message=await bounded(lines.next(),25000);
    assert(!message.done);
    return JSON.parse(message.value);
  }
  async function signal(command) {
    child.stdin.write(command+"\n");
    assert.equal(await receive(),command);
  }
  const folder=join(base,role+" & 回访","research","sessions");
  function launcher() {
    const files=readdirSync(folder).filter(name=>/^open-[a-f0-9]{16}\.html$/.test(name));
    assert.equal(files.length,1);
    return pathToFileURL(join(folder,files[0])).href;
  }
  try {
    const {port,version}=await receive();
    assert(Number.isInteger(port) && port>=1024 && port<=65535);
    assert.match(version,/^\d+\.\d+\.\d+(?:\.dev\d+)?$/);
    const origin="http://127.0.0.1:"+port;
    const actions=role==="controller"?["health","projects","tasks","plans"]:["index"];
    await exercise({role,origin,actions,signal,launcher});
    return version;
  } finally {
    child.stdin.end("stop\n");
    assert.equal(await bounded(exited,15000),0);
  }
}

async function profile(service,name,run) {
  const context=await chromium.launchPersistentContext(join(base,service.role+" "+name),{
    headless:true,chromiumSandbox:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,locale:"zh-CN",viewport:desktop,
    acceptDownloads:false,serviceWorkers:"block",args:[
      "--disable-background-networking","--disable-component-update","--disable-sync",
      "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    ]
  });
  try {
    context.setDefaultTimeout(12000);
    const version=context.browser()?.version();
    if (version) {
      assert.match(version,/^\d+(\.\d+){2,3}$/);
      browserVersion??=version;
      assert.equal(version,browserVersion);
    }
    for (const page of context.pages()) assert.equal(page.url(),"about:blank");
    await context.route("**/*",async route=>{
      try {
        const request=route.request(),url=new URL(request.url());
        if (url.protocol==="file:") {
          assert.equal(url.href,service.launcher());
          assert.equal(request.method(),"GET");
        } else {
          assert.equal(url.origin,service.origin);
          assert(!url.search && !url.username && !url.password);
          if (request.method()==="POST") {
            assert(["/v1/pair","/v1/session","/v1/action"].includes(url.pathname));
            if (url.pathname==="/v1/action") {
              assert(service.actions.includes(request.postDataJSON().action));
            }
          } else {
            assert.equal(request.method(),"GET");
            assert(!url.pathname.startsWith("/v1/"));
          }
        }
        await route.continue();
      } catch {
        errors++;
        await route.abort().catch(()=>{});
      }
    });
    await run(context);
    assert.equal(errors,0);
    // Close all tabs, including Chromium's initial empty page, before shutting it down.
    for (const page of context.pages()) await page.close();
    assert.equal(context.pages().length,0);
  } finally {
    await context.close();
  }
}

function checkURL(page,service,route="") {
  // Inspect only the public page location after the application has consumed the fragment.
  assert(page.url()===service.origin+"/"+(route?"#"+route:""));
}

async function ready(page,service,state,route="") {
  const idle="#shell:not([aria-busy]) ";
  await page.locator(idle+select+'[data-return-mode="'+state+'"]').waitFor({state:"attached"});
  await page.locator(idle+'.workspace .toolbar button[data-action="reload"]').waitFor();
  assert.equal(await page.locator(".local-workspace").count(),Number(service.role==="controller"));
  assert.equal(await page.locator("#local-warning:not(:empty)").count(),0);
  if (["","home","settings","diagnostics"].includes(route)) {
    const surface=page.getByRole("region",{name:"浏览器回访"});
    await surface.waitFor();
    assert.equal(await page.locator(manage).getAttribute("data-return-mode"),state);
    assert.equal(await page.locator(copy).count(),Number(state==="remembered"));
    const text=await surface.innerText();
    const labels={remembered:"已记住浏览器",tab:"仅当前标签",unknown:"回访设置待核对",missing:"回访资料不可用"};
    assert(text.includes(labels[state]));
    assert.match(text,/短会话(约剩|剩余不足|本段已到期)/);
    assert(!text.includes("127.0.0.1"));
  } else assert.equal(await page.locator(panel).count(),0);
  checkURL(page,service,route);
}

async function visit(page,service,route,state) {
  await page.locator('nav a[href="#'+route+'"]').click();
  await page.locator('#shell:not([aria-busy]) nav a[href="#'+route+'"][aria-current="page"]').waitFor();
  await ready(page,service,state,route);
}

async function fits(page) {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
    [...document.querySelectorAll("#sidebar,.browser-panel,.browser-panel button,#dialog[open],#dialog[open] .dialog-body")]
      .every(element=>element.scrollWidth<=element.clientWidth+1)));
}

async function denied(page,service,revoked=false) {
  await page.locator("#shell:not([aria-busy]) .welcome code").waitFor();
  const explanation="记住此浏览器的授权已失效。请从原启动入口重新配对。";
  if (service.role==="controller") {
    const code=await page.locator(".local-lock .welcome code").textContent();
    assert.equal(code,revoked?"BROWSER_CHANGED":"SESSION_REQUIRED");
    if (revoked) assert((await page.locator(".welcome").innerText()).includes(explanation));
  } else {
    const message=await page.locator('.welcome [role="alert"]').innerText();
    assert.equal(message,revoked?explanation:"当前页签没有有效会话。");
  }
  assert.equal(await page.locator("#shell [data-action],#shell form,.workspace").count(),0);
  checkURL(page,service);
}

async function deniedReload(page,service,revoked) {
  let actions=0;
  const count=request=>{ if (request.url()===service.origin+"/v1/action") actions++; };
  page.on("request",count);
  await page.reload();
  await denied(page,service,revoked);
  page.off("request",count);
  assert.equal(actions,0);
}

async function open(context,service,expected,{pair=false,clock=false}={}) {
  const page=await context.newPage();
  if (clock) await page.clock.install();
  page.on("pageerror",()=>errors++);
  page.on("dialog",async dialog=>{ errors++; await dialog.dismiss().catch(()=>{}); });
  let actions=0,requests=0,pairs=0;
  page.on("request",request=>{
    if (request.url()===service.origin+"/v1/action") requests++;
  });
  page.on("response",response=>{
    if (!response.ok()) return;
    if (response.url()===service.origin+"/v1/action") actions++;
    if (response.url()===service.origin+"/v1/pair") pairs++;
  });
  await page.goto(pair?service.launcher():service.origin+"/",{waitUntil:"commit"});
  if (expected==="denied" || expected==="revoked") {
    await denied(page,service,expected==="revoked");
    assert.equal(requests,0);
  } else {
    await ready(page,service,expected);
    assert(actions>0 && actions===requests);
  }
  assert.equal(pairs,Number(pair));
  return page;
}

async function capture(page,service,name) {
  checkURL(page,service);
  await fits(page);
  if (!shots) return;
  // Empty synthetic dashboards only. Omit even the short disposable controller identifier.
  assert(await page.evaluate(()=>!/(?:#pair=|bearer |file:|127\.0\.0\.1|[a-f0-9]{32})/i
    .test(document.body.innerText)));
  const mask=service.role==="controller"?[page.locator(".nav-foot .local small:last-child")]:[];
  const png=await page.screenshot({animations:"disabled",mask,maskColor:"#152f3a"});
  writeFileSync(join(shots,"browser-return-"+service.role+"-"+name+".png"),png,
    {flag:"wx",mode:0o600});
}

async function choose(page,service,state,{cancel=false,screen="",inline=false,route=""}={}) {
  const mobile=screen==="mobile";
  if (mobile) {
    await page.setViewportSize(narrow);
    if (!inline) await page.locator("#menu-open").click();
  }
  const button=page.locator((inline?manage:select)+'[data-return-mode="'+state+'"]');
  await button.scrollIntoViewIfNeeded();
  const source=await button.elementHandle();
  let operations=0;
  const count=request=>{ if (request.url()===service.origin+"/v1/action") operations++; };
  page.on("request",count);
  if (screen && state==="remembered") await capture(page,service,"remembered-"+screen);
  if (inline) await button.press("Enter");
  else await button.click();
  const dialog=page.locator("#dialog[open]");
  const accept=dialog.locator(".primary");
  await accept.waitFor();
  assert.equal((await accept.innerText()).trim(),state==="tab"?"记住此浏览器":"取消记住");
  const explanation=await dialog.innerText();
  assert(explanation.includes("共享设备") && explanation.includes("8 小时"));
  assert(explanation.includes("操作仍需独立批准"));
  if (state==="missing") {
    assert(explanation.includes("服务曾签发回访授权"));
    assert(!explanation.includes("复制回访网址"));
  }
  if (screen && state==="tab") await capture(page,service,"remember-"+screen);
  if (inline) await dialog.locator(cancel?"#dialog-close":".primary").press("Enter");
  else await dialog.locator(cancel?"#dialog-close":".primary").click();
  await dialog.waitFor({state:"hidden"});
  await ready(page,service,cancel?state:(state==="tab"?"remembered":"tab"),route);
  page.off("request",count);
  assert.equal(operations,0);
  assert(await source.evaluate(node=>node.isConnected && document.activeElement===node));
  if (mobile) {
    if (!inline) await page.keyboard.press("Escape");
    await page.setViewportSize(desktop);
  }
}

async function diagnostics(page,service) {
  const controller=service.role==="controller";
  const route=controller?"settings":"diagnostics";
  await visit(page,service,route,"remembered");
  const text=await page.locator("main").innerText();
  if (controller) {
    assert.match(text,/Open-LabMoor/);
    assert.match(text,/打开工作台/);
    assert.match(text,/controller --home ROOT revisit/);
    assert.match(text,/--no-browser/);
    assert.match(text,/open.*撤销/);
    assert.doesNotMatch(text,/controller --home ROOT open/);
  } else {
    assert.match(text,/再次双击原启动器/);
    assert.match(text,/原交互终端按 O 并回车/);
    assert.match(text,/按 R 并回车.*失效/);
    assert.doesNotMatch(text,/controller --home ROOT/);
  }
  await page.setViewportSize(narrow);
  await fits(page);
  // Capture the exact outgoing string for this synthetic tab only. Never touch the OS clipboard.
  await page.evaluate(()=>{
    let copied=false;
    Object.defineProperty(navigator,"clipboard",{configurable:true,value:{
      async writeText(value) { copied=value===location.origin+"/"; },
      copied() { return copied; }
    }});
  });
  let requests=0;
  const count=request=>{ if (request.method()==="POST") requests++; };
  page.on("request",count);
  await page.locator(copy).press("Enter");
  await page.locator("#notice.show").filter({hasText:"已复制回访网址"}).waitFor();
  assert(await page.evaluate(()=>navigator.clipboard.copied()));
  await page.evaluate(()=>Object.defineProperty(navigator,"clipboard",{value:undefined}));
  await page.locator(copy).click();
  const fallback=page.locator("#dialog[open]");
  await fallback.waitFor();
  assert((await fallback.locator("pre").innerText())===service.origin+"/");
  await fits(page);
  await page.keyboard.press("Escape");
  await fallback.waitFor({state:"hidden"});
  page.off("request",count);
  assert.equal(requests,0);
  await choose(page,service,"remembered",{inline:true,route,cancel:true});
  await page.setViewportSize(desktop);
  if (controller) {
    // Compatibility check only. Remove one advertised feature from a real fixture response.
    const endpoint=service.origin+"/v1/action";
    let changed=0;
    await page.route(endpoint,async intercepted=>{
      if (intercepted.request().postDataJSON().action!=="health") return intercepted.fallback();
      const response=await intercepted.fetch({maxRetries:0,maxRedirects:0});
      const data=await response.json();
      data.result.features=data.result.features.filter(name=>name!=="browser-revisit-1");
      changed++;
      await intercepted.fulfill({response,json:data});
    });
    await page.reload();
    await ready(page,service,"remembered",route);
    assert.equal(changed,1);
    assert.doesNotMatch(await page.locator("main").innerText(),/ROOT revisit/);
    assert.match(await page.locator("main").innerText(),/Open-LabMoor/);
    await page.unroute(endpoint);
  }
}

async function retainEdits(page,service) {
  const controller=service.role==="controller";
  const route=controller?"projects":"runs";
  await visit(page,service,route,"remembered");
  const input=page.locator(controller?'main input[name="name"]':'main input[name="query"]');
  const draft="未保存 Fold 2";
  await input.fill(draft);
  const field=await input.elementHandle();
  for (const state of ["remembered","tab"]) {
    await choose(page,service,state,{route});
    assert(await field.evaluate(node=>node.isConnected));
    assert.equal(await input.inputValue(),draft);
  }
  await visit(page,service,"home","remembered");
}

async function restrictedStorage(context,service) {
  await context.addInitScript(()=>Object.defineProperty(window,"indexedDB",{value:undefined}));
  const page=await open(context,service,"tab",{pair:true});
  let requests=0;
  page.on("request",request=>{ if (request.method()==="POST") requests++; });
  assert.match(await page.locator(panel).innerText(),/无法保存站点数据/);
  await page.locator(manage).click();
  const dialog=page.locator("#dialog[open]");
  await dialog.waitFor();
  assert.equal(await dialog.locator("#dialog-approve").count(),0);
  await page.keyboard.press("Escape");
  await ready(page,service,"tab");
  assert.equal(requests,0);
}

async function lostReply(context,service) {
  const page=await open(context,service,"tab",{pair:true});
  let changes=0;
  await page.route(service.origin+"/v1/session",async route=>{
    if (route.request().postDataJSON().op!=="remember") return route.fallback();
    changes++;
    // Discard a real service reply. The UI cannot infer whether the setting took effect.
    const response=await route.fetch({maxRetries:0,maxRedirects:0});
    assert(response.ok());
    await response.dispose();
    await route.abort();
  });
  await page.locator(manage).click();
  await page.locator("#dialog[open] #dialog-approve").click();
  const dialog=page.locator("#dialog[open]");
  await dialog.getByText(/无法确认这次设置/).waitFor();
  await dialog.locator("#dialog-close").click();
  await ready(page,service,"unknown");
  await page.locator(select).click();
  await dialog.getByText(/上次设置的结果无法确认/).waitFor();
  assert.equal(await dialog.locator("#dialog-approve").count(),0);
  await page.keyboard.press("Escape");
  await ready(page,service,"unknown");
  assert.equal(changes,1);
  const ops=[];
  page.on("request",request=>{
    if (request.url()===service.origin+"/v1/session") ops.push(request.postDataJSON().op);
  });
  await page.reload();
  await ready(page,service,"missing");
  assert.deepEqual(ops,["info"]);
  assert(await page.evaluate(async()=>!(await indexedDB.databases()).some(db=>db.name==="labmoor-browser-1")));
  await choose(page,service,"missing",{inline:true,cancel:true});
  assert.deepEqual(ops,["info"]);
  await choose(page,service,"missing",{inline:true});
  assert.deepEqual(ops,["info","forget"]);
  assert.equal(changes,1);
}

async function clearedStorage(context,service) {
  const page=await open(context,service,"tab",{pair:true});
  await choose(page,service,"tab",{inline:true});
  const sibling=await open(context,service,"remembered");
  // Remove only the isolated fixture's return data. Keep the live short session intact.
  await page.evaluate(async()=>{
    await new Promise((resolve,reject)=>{
      const request=indexedDB.deleteDatabase("labmoor-browser-1");
      request.onsuccess=()=>resolve();
      request.onblocked=request.onerror=()=>reject(new Error("blocked"));
    });
    Object.defineProperty(navigator,"clipboard",{value:{
      async writeText() { throw new Error("unexpected clipboard use"); }
    }});
  });
  const ops=[];
  context.on("request",request=>{
    if (request.url()===service.origin+"/v1/session") ops.push(request.postDataJSON().op);
  });
  await page.locator(copy).click();
  await ready(page,service,"missing");
  assert(await page.locator(manage).evaluate(node=>document.activeElement===node));
  assert.equal(await page.locator("dialog[open]").count(),0);
  await sibling.reload();
  await ready(sibling,service,"missing");
  assert.deepEqual(ops,["info"]);
  await choose(page,service,"missing");
  assert.deepEqual(ops,["info","forget"]);
  await deniedReload(sibling,service,true);
  await sibling.close();
  await choose(page,service,"tab",{inline:true});
  await choose(page,service,"remembered",{inline:true});
}

async function exercise(service) {
  const step=label=>{stage=service.role+" "+label;};
  step("initial pairing");
  await profile(service,"personal",async context=>{
    const original=await open(context,service,"tab",{pair:true});
    await capture(original,service,"home-desktop");
    step("cancel and reload");
    await choose(original,service,"tab",{cancel:true,screen:"desktop",inline:true});
    await original.reload();
    await ready(original,service,"tab");
    await original.close();
    step("default closed tab");
    const locked=await open(context,service,"denied");
    await locked.close();

    step("remember");
    await service.signal("reopen");
    const paired=await open(context,service,"tab",{pair:true});
    await paired.setViewportSize(narrow);
    await capture(paired,service,"home-mobile");
    await choose(paired,service,"tab",{screen:"mobile",inline:true});
    await paired.locator('.toolbar button[data-action="theme"]').click();
    await paired.locator('html[data-theme="dark"]').waitFor();
    await paired.setViewportSize(narrow);
    await capture(paired,service,"home-remembered-dark");
    await paired.setViewportSize(desktop);
    step("diagnostics and copy");
    await diagnostics(paired,service);
    step("keep ongoing edits");
    await retainEdits(paired,service);
    await paired.close();
    step("new tab");
    await open(context,service,"remembered");
  });

  step("independent profile");
  await profile(service,"fresh",async context=>{
    const locked=await open(context,service,"denied");
    assert(await locked.evaluate(async()=>!(await indexedDB.databases()).some(db=>db.name==="labmoor-browser-1")));
  });

  step("restarted browser");
  await profile(service,"personal",async context=>{
    const page=await open(context,service,"remembered",{clock:true});
    step("same page beyond eight hours");
    await service.signal("advance");
    await page.clock.fastForward(delay);
    const [response]=await Promise.all([
      page.waitForResponse(r=>r.url()===service.origin+"/v1/action"),
      page.locator('.toolbar button[data-action="reload"]').click()
    ]);
    assert(response.ok());
    await ready(page,service,"remembered");

    step("reload with expired tab");
    await service.signal("advance");
    await page.reload();
    await ready(page,service,"remembered");

    step("forget");
    const sibling=await open(context,service,"remembered");
    await choose(page,service,"remembered",{screen:"desktop",cancel:true});
    step("forget during final minute");
    await service.signal("near-end");
    await page.clock.fastForward((8*3600-50)*1000);
    assert.match(await page.locator(panel).innerText(),/剩余不足 1 分钟/);
    await choose(page,service,"remembered",{screen:"mobile"});
    step("revoked sibling");
    await deniedReload(sibling,service,true);
    step("kept current tab");
    await page.reload();
    await ready(page,service,"tab");
    step("forget kept original deadline");
    await service.signal("one-minute");
    await deniedReload(page,service,false);
    await page.close();
    await sibling.close();
    step("forgotten profile");
    await open(context,service,"denied");
  });

  step("forgotten after restart");
  await profile(service,"personal",async context=>{
    const locked=await open(context,service,"denied");
    await locked.close();
    await service.signal("reopen");
    const old=await open(context,service,"tab",{pair:true});
    await choose(old,service,"tab");
    step("manual re-pairing");
    await service.signal("reopen");
    await deniedReload(old,service,true);
    await old.close();
    const stale=await open(context,service,"revoked");
    await stale.close();
    const replacement=await open(context,service,"tab",{pair:true});
    step("default expiry");
    await service.signal("advance");
    await deniedReload(replacement,service,false);
  });
  step("unavailable browser storage");
  await service.signal("reopen");
  await profile(service,"restricted",context=>restrictedStorage(context,service));
  step("lost response");
  await service.signal("reopen");
  await profile(service,"lost",context=>lostReply(context,service));
  step("cleared return data");
  await service.signal("reopen");
  await profile(service,"cleared",context=>clearedStorage(context,service));
}

function cleanup() {
  const current=lstatSync(base,{bigint:true});
  assert(current.isDirectory() && !current.isSymbolicLink());
  assert(current.dev===original.dev && current.ino===original.ino);
  assert(realpathSync(base)===base && dirname(base)===temp && basename(base).startsWith("lm-return-"));
  rmSync(base,{recursive:true,maxRetries:6,retryDelay:120});
}

try {
  let version;
  try {
    version=await serve("research",exercise);
    assert.equal(await serve("controller",exercise),version);
    assert.equal(errors,0);
    stage="cleanup";
  } finally {
    cleanup();
  }
  console.log(JSON.stringify({
    edition:source?"source":"wheel",version,chromium:browserVersion,workbenches:["research","controller"],
    defaultTab:true,rememberedRestart:true,freshProfileDenied:true,
    desktopAndNarrowHome:true,diagnostics:true,keyboardAndFocus:true,unsavedEdits:true,
    simulatedClipboardRootOnly:true,manualCopy:true,restrictedStorage:true,discardedReplyNoRetry:true,
    lostEnrollmentReloadRevocable:true,clearedDataRevocable:true,simulatedMissingRevisitFeature:true,
    simulatedJumpSeconds:delay/1000,activeTabResumed:true,expiredTabReloaded:true,
    noImplicitStorage:true,forgetPreservedDeadline:true,forgottenProfileDenied:true,siblingRevoked:true,manualPairingRevoked:true
  }));
} catch {
  // Browser and subprocess failures may include a private URL. Report no raw diagnostics.
  console.error("Browser return failed during "+stage+".");
  process.exitCode=1;
}
