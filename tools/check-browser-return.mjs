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

function checkURL(page,service) {
  // Inspect only the public page location after the application has consumed the fragment.
  assert(page.url()===service.origin+"/");
}

async function ready(page,service,state) {
  const idle="#shell:not([aria-busy]) ";
  await page.locator(idle+select+'[data-return-mode="'+state+'"]').waitFor();
  await page.locator(idle+'.workspace .toolbar button[data-action="reload"]').waitFor();
  assert.equal(await page.locator(".local-workspace").count(),Number(service.role==="controller"));
  assert.equal(await page.locator("#local-warning:not(:empty)").count(),0);
  checkURL(page,service);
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
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
    [...document.querySelectorAll("#sidebar,#dialog[open],#dialog[open] .dialog-body")]
      .every(element=>element.scrollWidth<=element.clientWidth+1)));
  if (!shots) return;
  // Empty synthetic dashboards only. Omit even the short disposable controller identifier.
  assert(await page.evaluate(()=>!/(?:#pair=|bearer |file:|127\.0\.0\.1|[a-f0-9]{32})/i
    .test(document.body.innerText)));
  const mask=service.role==="controller"?[page.locator(".nav-foot .local small:last-child")]:[];
  const png=await page.screenshot({animations:"disabled",mask,maskColor:"#152f3a"});
  writeFileSync(join(shots,"browser-return-"+service.role+"-"+name+".png"),png,
    {flag:"wx",mode:0o600});
}

async function choose(page,service,state,{cancel=false,screen=""}={}) {
  const mobile=screen==="mobile";
  if (mobile) {
    await page.setViewportSize(narrow);
    await page.locator("#menu-open").click();
  }
  const button=page.locator(select+'[data-return-mode="'+state+'"]');
  await button.scrollIntoViewIfNeeded();
  if (screen && state==="remembered") await capture(page,service,"remembered-"+screen);
  await button.click();
  const dialog=page.locator("#dialog[open]");
  const accept=dialog.locator(".primary");
  await accept.waitFor();
  assert.equal((await accept.innerText()).trim(),state==="tab"?"记住此浏览器":"取消记住");
  const explanation=await dialog.innerText();
  assert(explanation.includes("共享设备") && explanation.includes("8 小时"));
  assert(explanation.includes("操作仍需独立批准"));
  if (screen && state==="tab") await capture(page,service,"remember-"+screen);
  await dialog.locator(cancel?"#dialog-close":".primary").click();
  await dialog.waitFor({state:"hidden"});
  if (mobile) {
    await page.keyboard.press("Escape");
    await page.setViewportSize(desktop);
  }
  await ready(page,service,cancel?state:(state==="tab"?"remembered":"tab"));
}

async function exercise(service) {
  const step=label=>{stage=service.role+" "+label;};
  step("initial pairing");
  await profile(service,"personal",async context=>{
    const original=await open(context,service,"tab",{pair:true});
    step("cancel and reload");
    await choose(original,service,"tab",{cancel:true,screen:"desktop"});
    await original.reload();
    await ready(original,service,"tab");
    await original.close();
    step("default closed tab");
    const locked=await open(context,service,"denied");
    await locked.close();

    step("remember");
    await service.signal("reopen");
    const paired=await open(context,service,"tab",{pair:true});
    await choose(paired,service,"tab",{screen:"mobile"});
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
    simulatedJumpSeconds:delay/1000,activeTabResumed:true,expiredTabReloaded:true,
    noImplicitStorage:true,forgetPreservedDeadline:true,forgottenProfileDenied:true,siblingRevoked:true,manualPairingRevoked:true
  }));
} catch {
  // Browser and subprocess failures may include a private URL. Report no raw diagnostics.
  console.error("Browser return failed during "+stage+".");
  process.exitCode=1;
}
