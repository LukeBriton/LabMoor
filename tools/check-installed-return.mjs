/** Real installed CPU launcher, operator CLI, and disposable Chromium profiles.
 * LABMOOR_TEST_PYTHON=/absolute/python node tools/check-installed-return.mjs --wheel FILE --sha256 SHA
 * Append --after-eight-hours to leave the real service idle with all browsers closed.
 * Use an independently trusted local wheel. No existing application or controller is an input.
 */
import {strict as assert} from "node:assert";
import {execFile} from "node:child_process";
import {existsSync,lstatSync,mkdtempSync,readdirSync,readFileSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {basename,dirname,isAbsolute,join,resolve} from "node:path";
import {setTimeout as sleep} from "node:timers/promises";
import {fileURLToPath,pathToFileURL} from "node:url";

const [fileFlag,file,pinFlag,pin,duration]=process.argv.slice(2);
const longTest=duration==="--after-eight-hours";
let idleSeconds=0;
const python=process.env.LABMOOR_TEST_PYTHON;
const executablePath=process.env.LABMOOR_CHROMIUM;
const local=path=>path && isAbsolute(path) && !/^[/\\]{2}/.test(path);
if (process.argv.length!==(longTest?7:6) || fileFlag!=="--wheel" || pinFlag!=="--sha256" ||
    !file || !local(resolve(file)) || !/^labmoor-[0-9a-z.]+-py3-none-any\.whl$/.test(basename(file)) ||
    !/^[0-9a-fA-F]{64}$/.test(pin) || !local(python) || !local(tmpdir()) ||
    (executablePath && !local(executablePath)) || process.env.PWDEBUG || process.env.DEBUG ||
    process.env.NODE_DEBUG || process.env.NODE_DEBUG_NATIVE) {
  console.error("Use --wheel FILE --sha256 SHA [--after-eight-hours] with LABMOOR_TEST_PYTHON, local paths and no debug logging.");
  process.exit(2);
}

const installer=fileURLToPath(new URL("install-local.py",import.meta.url));
const wheel=resolve(file);
const {chromium}=await import("playwright-core");
const temp=realpathSync(tmpdir());
const base=mkdtempSync(join(temp,"lm-installed-return-"));
const owned=lstatSync(base,{bigint:true});
const app=join(base,"应用 & App"),home=join(base,"工作台 & CPU");
const interpreter=join(app,process.platform==="win32"?"Scripts/python.exe":"bin/python");
const entry=join(app,"workbench.py"),runtime=join(home,"runtime.json");
const folder=join(home,"research","sessions");
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,
  TEMP:base,TMP:base,TMPDIR:base,LC_ALL:"C.UTF-8",PIP_NO_INDEX:"1"});
let stage="offline installation",report,active,browserVersion,errors=0;
let mayBeRunning=false;

// Never inherit child output: even a successful first launch prints a private filename.
function run(command,args,expected=0) {
  return new Promise((done,fail)=>{
    execFile(command,["-I","-B","-X","utf8",...args],
      {env,cwd:base,windowsHide:true,timeout:90000,maxBuffer:131072,encoding:"utf8"},
      (error,out,err)=>{
        if ((error?.code??0)!==expected || err || error?.signal) return fail(new Error("child"));
        done(out.trim());
      });
  });
}
const launch=(...args)=>run(interpreter,[entry,...args]);
async function cli(args,status=0) {
  return JSON.parse(await run(interpreter,["-m","labmoor","controller","--home",home,...args],status));
}

function pending() {
  if (!existsSync(folder)) return null;
  const names=readdirSync(folder);
  if (!names.length) return null;
  assert(names.length===1 && /^open-[0-9a-f]{16}\.html$/.test(names[0]));
  const file=join(folder,names[0]);
  assert(lstatSync(file).isFile());
  return pathToFileURL(file).href;
}

async function online() {
  const status=await cli(["status"]);
  assert(status.ok && status.service==="ONLINE" && status.build===report.build);
  assert(status.controller.startsWith(report.controller_tag) && status.features.includes("browser-revisit-1"));
  assert(Object.values(status.counts).every(n=>n===0));
  const data=JSON.parse(readFileSync(runtime,"utf8"));
  for (const key of ["controller","instance","build"]) assert(data[key]===status[key]);
  assert(Number.isInteger(data.port) && data.port>=1024 && data.port<=65535);
  const current={instance:status.instance,controller:status.controller,root:"http://127.0.0.1:"+data.port+"/"};
  if (active) assert.deepEqual(current,active);
  active=current;
  return current;
}

async function noOpen() {
  mayBeRunning=true;
  const result=await launch("--no-open");
  const match=/^Open within 3 min under the controller root: research\/sessions\/(open-[0-9a-f]{16}\.html)$/.exec(result);
  assert(match && pending()===pathToFileURL(join(folder,match[1])).href);
  await online();
  return pending();
}

async function unavailable(stopped=false) {
  const before=pending();
  const reply=await cli(["revisit","--no-browser"],stopped?4:3);
  assert.deepEqual(reply,{ok:false,error:{code:stopped?"SERVICE_UNAVAILABLE":"BROWSER_NOT_REMEMBERED"}});
  assert(before===pending());
  if (stopped) {
    assert(!before && !existsSync(runtime));
    assert((await cli(["status"])).service==="STOPPED");
  } else await online();
}

async function revisit() {
  assert(!pending());
  const reply=await cli(["revisit","--no-browser"]);
  assert.deepEqual(reply,{ok:true,opened:false,return_url:active.root});
  await online();
  assert(!pending());
  return reply.return_url;
}

// Intercept only the OS browser handoff. Execute the installed no-argument launcher itself.
const handoff=String.raw`
import json, re, runpy, sys, webbrowser
from unittest.mock import patch
sys.argv=sys.argv[1:]
with patch.object(webbrowser, "open", return_value=True) as opened:
    try:
        runpy.run_path(sys.argv[0], run_name="__main__")
    except SystemExit as exc:
        assert exc.code == 0
    assert opened.call_count == 1
    url = opened.call_args.args[0]
    assert re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}/", url)
    opened.assert_called_once_with(url, new=2, autoraise=True)
    print(json.dumps(url))
`;
async function defaultOpen() {
  const url=JSON.parse(await run(interpreter,["-c",handoff,entry]));
  assert(url===active.root && !pending());
  await online();
  return url;
}

async function stop() {
  const current=await online();
  const stopped=JSON.parse(await launch("--stop"));
  assert(stopped.ok && stopped.service==="STOPPED" && stopped.instance===current.instance);
  assert(stopped.controller===current.controller);
  for (let i=0;i<50 && existsSync(runtime);i++) await sleep(100);
  assert(!existsSync(runtime) && !pending());
  active=null;
  mayBeRunning=false;
}

async function profile(name,test) {
  const context=await chromium.launchPersistentContext(join(base,name),{
    headless:true,chromiumSandbox:true,executablePath,env,timeout:30000,locale:"zh-CN",
    viewport:{width:1440,height:960},acceptDownloads:false,serviceWorkers:"block",
    args:["--disable-background-networking","--disable-component-update","--disable-sync",
      "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
  });
  try {
    context.setDefaultTimeout(12000);
    const version=context.browser()?.version();
    assert(/^\d+(\.\d+){2,3}$/.test(version));
    browserVersion??=version;
    assert(version===browserVersion);
    for (const page of context.pages()) assert(page.url()==="about:blank");
    context.on("weberror",()=>errors++);
    context.on("dialog",dialog=>{ errors++; void dialog.dismiss().catch(()=>{}); });
    await context.route("**/*",async route=>{
      try {
        const request=route.request(),url=new URL(request.url());
        if (url.protocol==="file:") {
          assert(url.href===pending() && request.method()==="GET");
        } else {
          assert(url.origin+"/"===active.root && !url.username && !url.password && !url.search);
          if (request.method()==="POST") {
            assert(["/v1/pair","/v1/session","/v1/action"].includes(url.pathname));
            if (url.pathname==="/v1/action") {
              assert(["health","projects","plans","tasks"].includes(request.postDataJSON().action));
            }
          } else assert(request.method()==="GET" && !url.pathname.startsWith("/v1/"));
        }
        await route.continue();
      } catch {
        errors++;
        await route.abort().catch(()=>{});
      }
    });
    await test(context);
    for (const page of context.pages()) await page.close();
    assert(context.pages().length===0);
  } finally {
    await context.close();
  }
  assert(errors===0);
}

const selector='.nav-foot button[data-action="browser-session"]';
async function ready(page,mode) {
  const idle="#shell:not([aria-busy]) ";
  await page.locator(idle+selector+'[data-return-mode="'+mode+'"]').waitFor();
  await page.locator(idle+'.workspace .toolbar button[data-action="reload"]').waitFor();
  assert(page.url()===active.root && !pending());
  assert(await page.locator(".local-workspace").count()===1);
  assert(await page.locator("#local-warning:not(:empty)").count()===0);
  assert(await page.locator('.browser-panel [data-action="browser-copy"]').count()===Number(mode==="remembered"));
}

async function visit(page,mode,url=null) {
  const pair=url?.startsWith("file:")??false;
  if (url) assert(url===(pair?pending():active.root));
  let paired=0,actions=0,sessions=0,health;
  function track(request) {
    if (request.url()===active.root+"v1/pair") paired++;
    if (request.url()===active.root+"v1/session") sessions++;
    if (request.url()===active.root+"v1/action") actions++;
  }
  function response(reply) {
    if (reply.ok() && reply.url()===active.root+"v1/action" &&
        reply.request().postDataJSON().action==="health") health=reply;
  }
  page.on("request",track);
  page.on("response",response);
  if (url) await page.goto(url,{waitUntil:"commit"});
  else await page.reload();
  if (mode==="tab" || mode==="remembered") {
    await ready(page,mode);
    assert(actions>0 && health);
    const {result}=await health.json();
    assert(result.instance===active.instance && result.controller===active.controller);
    if (mode==="remembered" && url) assert(sessions>=2);
  } else {
    const lock=page.locator("#shell:not([aria-busy]) .welcome code");
    await lock.waitFor();
    assert(await lock.textContent()===mode);
    assert(!actions && !health && page.url()===active.root);
    assert(await page.locator("#shell [data-action],#shell form,.workspace").count()===0);
  }
  assert(paired===Number(pair));
  page.off("request",track);
  page.off("response",response);
}

async function remember(page) {
  await page.locator(selector+'[data-return-mode="tab"]').click();
  const dialog=page.locator("#dialog[open]");
  const confirm=dialog.locator(".primary");
  assert((await confirm.innerText()).trim()==="记住此浏览器");
  assert((await dialog.innerText()).includes("共享设备"));
  await confirm.click();
  await dialog.waitFor({state:"hidden"});
  await ready(page,"remembered");
}

async function exercise() {
  await run(python,[installer,"--wheel",wheel,"--sha256",pin,"--local-cpu",
    "--initialize","--app",app,"--home",home]);
  report=JSON.parse(await launch("--check"));
  assert(report.ok && report.target==="local-cpu" && report.runs===0);
  assert(report.wheel_sha256===pin.toLowerCase() && basename(file)==="labmoor-"+report.version+"-py3-none-any.whl");
  stage="offline revisit";
  await unavailable(true);
  stage="first pairing";
  const first=await noOpen();
  const original=active;
  await unavailable();
  await profile("personal",async context=>{
    const page=await context.newPage();
    await visit(page,"tab",first);
    stage="unremembered revisit keeps tab";
    await unavailable();
    await visit(page,"tab");
    stage="remember browser";
    await remember(page);
  });

  if (longTest) {
    stage="idle across the eight-hour bearer lifetime";
    const interval=8*3600+120;
    const since=process.hrtime.bigint(),utc=Date.now();
    console.log(JSON.stringify({stage,version:report.version,from:new Date(utc).toISOString(),
      earliestRevisit:new Date(utc+interval*1000).toISOString()}));
    await sleep(interval*1000);
    idleSeconds=Number((process.hrtime.bigint()-since)/1000000000n);
    assert(idleSeconds>8*3600 && Date.now()-utc>8*3600*1000);
    await online();
    assert(!pending() && active.instance===original.instance);
  }
  stage="revisit after browser exit";
  const url=await revisit();
  await profile("separate",async context=>{
    await visit(await context.newPage(),"SESSION_REQUIRED",url);
  });
  stage="restart original profile";
  let replacement;
  await profile("personal",async context=>{
    const page=await context.newPage();
    await visit(page,"remembered",url);
    stage="default launcher handoff";
    const returned=await defaultOpen();
    const second=await context.newPage();
    await visit(second,"remembered",returned);
    await second.close();
    await visit(page,"remembered");
    stage="explicit re-pair revokes existing tab";
    replacement=await noOpen();
    assert(replacement!==first);
    await unavailable();
    await visit(page,"BROWSER_CHANGED");
  });

  stage="old profile denied after re-pair";
  await profile("personal",async context=>{
    await visit(await context.newPage(),"BROWSER_CHANGED",url);
    stage="replacement pairing";
    const page=await context.newPage();
    await visit(page,"tab",replacement);
    await remember(page);
  });
  assert(await revisit()===url);
  stage="service shutdown";
  await stop();
  await unavailable(true);
  stage="service restart";
  mayBeRunning=true;
  const start=await cli(["start"]);
  const restarted=await online();
  assert(start.ok && !start.already && start.instance===restarted.instance);
  assert(restarted.instance!==original.instance && restarted.controller===original.controller);
  assert(!pending());
  await unavailable();
  stage="new service requires pairing";
  await profile("personal",async context=>{
    const reason=restarted.root===original.root?"BROWSER_CHANGED":"SESSION_REQUIRED";
    await visit(await context.newPage(),reason,restarted.root);
    const fresh=await noOpen();
    await visit(await context.newPage(),"tab",fresh);
  });
  stage="clean stop";
  await stop();
  await unavailable(true);
}

function cleanup() {
  const current=lstatSync(base,{bigint:true});
  assert(current.isDirectory() && !current.isSymbolicLink());
  assert(current.dev===owned.dev && current.ino===owned.ino);
  assert(realpathSync(base)===base && dirname(base)===temp && basename(base).startsWith("lm-installed-return-"));
  rmSync(base,{recursive:true,maxRetries:8,retryDelay:150});
}

try {
  try {
    await exercise();
    stage="cleanup";
  } finally {
    // Only the new, verified application may stop its own service. Never signal a PID.
    if (mayBeRunning) {
      const status=await cli(["status"]);
      if (status.service==="ONLINE") await stop();
      else assert(status.ok && status.service==="STOPPED" && !existsSync(runtime));
    }
    cleanup();
  }
  console.log(JSON.stringify({
    version:report.version,chromium:browserVersion,installedLocalCPU:true,idleSeconds,
    failedRevisitPreservedTab:true,rememberedAfterExit:true,sameService:true,
    separateProfileDenied:true,simulatedDesktopHandoff:true,explicitPairingRevoked:true,
    stoppedRevisitRefused:true,restartRequiredPairing:true,cleaned:true
  }));
} catch {
  // Raw diagnostics can contain a pairing file, controller identity or browser URL.
  console.error("Installed return check failed during "+stage+".");
  process.exitCode=1;
}
