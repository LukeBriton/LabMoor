/** Test actual Chromium profile restarts against both disposable loopback workbenches.
 * LABMOOR_TEST_PYTHON=/absolute/python node tools/check-browser-return.mjs --source
 * Use --require-wheel to check an existing candidate installation. No pytest required.
 */
import {strict as assert} from "node:assert";
import {spawn} from "node:child_process";
import {existsSync,lstatSync,mkdtempSync,readdirSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {basename,dirname,isAbsolute,join} from "node:path";
import {createInterface} from "node:readline";
import {fileURLToPath,pathToFileURL} from "node:url";

const repo=fileURLToPath(new URL("../",import.meta.url));
const mode=process.argv[2];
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
    env,timeout:30000,locale:"zh-CN",viewport:{width:1440,height:960},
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

async function denied(page,service) {
  await page.locator("#shell:not([aria-busy]) .welcome code").waitFor();
  if (service.role==="controller") {
    assert.equal(await page.locator(".local-lock .welcome code").textContent(),"SESSION_REQUIRED");
  } else {
    assert.match(await page.locator('.welcome [role="alert"]').innerText(),/当前页签没有有效会话/);
  }
  assert.equal(await page.locator(select+",.workspace").count(),0);
  checkURL(page,service);
}

async function open(context,service,expected,{pair=false,clock=false}={}) {
  const page=await context.newPage();
  if (clock) await page.clock.install();
  page.on("pageerror",()=>errors++);
  page.on("dialog",async dialog=>{ errors++; await dialog.dismiss().catch(()=>{}); });
  let actions=0,pairs=0;
  page.on("response",response=>{
    if (!response.ok()) return;
    if (response.url()===service.origin+"/v1/action") actions++;
    if (response.url()===service.origin+"/v1/pair") pairs++;
  });
  await page.goto(pair?service.launcher():service.origin+"/",{waitUntil:"commit"});
  if (expected==="denied") await denied(page,service);
  else await ready(page,service,expected);
  assert.equal(actions>0,expected!=="denied");
  assert.equal(pairs,Number(pair));
  return page;
}

async function choose(page,service,state,{cancel=false}={}) {
  await page.locator(select+'[data-return-mode="'+state+'"]').click();
  const dialog=page.locator("#dialog[open]");
  const accept=dialog.locator(".primary");
  await accept.waitFor();
  assert.equal((await accept.innerText()).trim(),state==="tab"?"记住此浏览器":"取消记住");
  const explanation=await dialog.innerText();
  assert(explanation.includes("共享设备") && explanation.includes("8 小时"));
  assert(explanation.includes("操作仍需独立批准"));
  await dialog.locator(cancel?"#dialog-close":".primary").click();
  await dialog.waitFor({state:"hidden"});
  await ready(page,service,cancel?state:(state==="tab"?"remembered":"tab"));
}

async function exercise(service) {
  const step=label=>{stage=service.role+" "+label;};
  step("initial pairing");
  await profile(service,"personal",async context=>{
    const original=await open(context,service,"tab",{pair:true});
    step("cancel and reload");
    await choose(original,service,"tab",{cancel:true});
    await original.reload();
    await ready(original,service,"tab");
    await original.close();
    step("default closed tab");
    const locked=await open(context,service,"denied");
    await locked.close();

    step("remember");
    await service.signal("reopen");
    const paired=await open(context,service,"tab",{pair:true});
    await choose(paired,service,"tab");
    await paired.close();
    step("new tab");
    await open(context,service,"remembered");
  });

  step("independent profile");
  await profile(service,"fresh",context=>open(context,service,"denied"));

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
    await choose(page,service,"remembered");
    step("revoked sibling");
    await sibling.reload();
    await denied(sibling,service);
    await page.reload();
    await ready(page,service,"tab");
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
    await old.reload();
    await denied(old,service);
    await old.close();
    const stale=await open(context,service,"denied");
    await stale.close();
    const replacement=await open(context,service,"tab",{pair:true});
    step("default expiry");
    await service.signal("advance");
    await replacement.reload();
    await denied(replacement,service);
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
    forgottenProfileDenied:true,siblingRevoked:true,manualPairingRevoked:true
  }));
} catch {
  // Browser and subprocess failures may include a private URL. Report no raw diagnostics.
  console.error("Browser return failed during "+stage+".");
  process.exitCode=1;
}
