/** Disposable installed research App, two service lifetimes and persistent Chromium profiles.
 * LABMOOR_TEST_PYTHON=/absolute/python node tools/check-research-background.mjs --wheel FILE --sha256 SHA
 * Append --after-eight-hours for a real interval with every test browser closed.
 * Supply an independently trusted local wheel. The only controller, App and profiles are created here.
 */
import {strict as assert} from "node:assert";
import {spawn} from "node:child_process";
import {existsSync,lstatSync,mkdtempSync,readdirSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {basename,dirname,isAbsolute,join,resolve} from "node:path";
import {setTimeout as sleep} from "node:timers/promises";
import {fileURLToPath,pathToFileURL} from "node:url";

const [mode,file,flag,pin,duration]=process.argv.slice(2);
const longTest=duration==="--after-eight-hours";
let idleSeconds=0;
const python=process.env.LABMOOR_TEST_PYTHON,executablePath=process.env.LABMOOR_CHROMIUM;
const local=path=>path && isAbsolute(path) && !/^[/\\]{2}/.test(path);
if (process.argv.length!==(longTest?7:6) || mode!=="--wheel" || !file || !local(resolve(file)) ||
    !/^labmoor-[0-9a-z.]+-py3-none-any\.whl$/.test(basename(file)) ||
    flag!=="--sha256" || !/^[0-9a-fA-F]{64}$/.test(pin) || !local(python) || !local(tmpdir()) ||
    (executablePath && !local(executablePath)) || process.env.DEBUG || process.env.PWDEBUG ||
    process.env.NODE_DEBUG || process.env.NODE_DEBUG_NATIVE) {
  console.error("Use --wheel FILE --sha256 SHA [--after-eight-hours] with LABMOOR_TEST_PYTHON, local paths and no debug logging.");
  process.exit(2);
}

const {chromium}=await import("playwright-core");
const installer=fileURLToPath(new URL("install-local.py",import.meta.url));
const temp=realpathSync.native(tmpdir());
const base=mkdtempSync(join(temp,"lm-bg-research-"));
const app=join(base,"应用 & App"),home=join(base,"研究 & 后台");
const launcher=join(app,"workbench.py"),sessions=join(home,"research","sessions");
const interpreter=join(app,process.platform==="win32"?"Scripts/python.exe":"bin/python");
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,TEMP:base,TMP:base,
  TMPDIR:base,LC_ALL:"C.UTF-8",PIP_NO_INDEX:"1"});
let stage="offline installation",initial,build,active,origin,browserVersion;
let mayBeRunning=false,stopSent=false,browserOpen=false,errors=0,pairs=0,actions=0;
const names=new Set(),instances=new Set();

function identity(path,directory=false) {
  const info=lstatSync(path,{bigint:true});
  assert(!info.isSymbolicLink() && (directory?info.isDirectory():info.isFile() && info.nlink===1n));
  return [info.dev,info.ino];
}
const owners=new Map([[base,identity(base,true)]]);
function ownRoot() {
  assert(realpathSync.native(base)===base && dirname(base)===temp && basename(base).startsWith("lm-bg-research-"));
  for (const [path,id] of owners) assert.deepEqual(identity(path,path!==launcher),id);
}

// Never relay subprocess output or send signals. Only the authenticated service can confirm a stop.
async function run(command,args) {
  ownRoot();
  return new Promise((done,fail)=>{
    const child=spawn(command,["-I","-B","-X","utf8",...args],{env,cwd:base,windowsHide:true,
      stdio:["ignore","pipe","pipe"]});
    let out="",err="";
    child.stdout.setEncoding("utf8").on("data",chunk=>{ if (out.length<=131072) out+=chunk; });
    child.stderr.setEncoding("utf8").on("data",chunk=>{ if (err.length<=131072) err+=chunk; });
    child.on("error",fail);
    child.on("close",(code,signal)=>{
      if (!Number.isInteger(code) || signal || out.length>131072 || err.length>131072) fail(new Error("child"));
      else done({code,out:out.trim(),err:err.trim()});
    });
  });
}

function success(reply) {
  assert(reply.code===0 && !reply.err);
  return JSON.parse(reply.out);
}
const bound=(...args)=>run(interpreter,[launcher,...args]);
const appResult=async(...args)=>success(await bound(...args));
const cli=(verb,...args)=>run(interpreter,["-m","labmoor","--home",home,"workbench",verb,"--json",...args]);
function cliResult(reply) {
  const {ok,schema_version,...result}=success(reply);
  assert(ok===true && schema_version===1);
  return result;
}

// Compare the file identity without ever reading a pairing code or private runtime record.
function pending() {
  if (!existsSync(sessions)) return null;
  identity(sessions,true);
  const files=readdirSync(sessions).filter(name=>name.startsWith("open-"));
  if (!files.length) return null;
  assert(files.length===1 && /^open-[0-9a-f]{16}\.html$/.test(files[0]));
  const path=join(sessions,files[0]);
  return {name:"research/sessions/"+files[0],url:pathToFileURL(path).href,id:identity(path)};
}
function issued(result) {
  const current=pending();
  assert(current && current.name===result.launcher && result.opened===false && !names.has(current.name));
  names.add(current.name);
  return current.url;
}

function scope(result,state,extra=[]) {
  assert(result.service===state && result.controller_tag===initial.controller_tag &&
    /^[a-f0-9]{64}$/.test(result.build) && (!build || build===result.build));
  const fields=["service","controller_tag","build",...extra];
  if (state==="ONLINE") fields.push("instance","started","remembered");
  assert(Object.keys(result).every(k=>fields.includes(k)));
}

function online(result,remembered,extra=[]) {
  scope(result,"ONLINE",extra);
  const {instance,started}=result;
  assert(/^[0-9a-f]{32}$/.test(instance) && result.remembered===remembered);
  assert((typeof started==="string" && Number.isFinite(Date.parse(started))) ||
    (Number.isSafeInteger(started) && started>0));
  if (active) assert.deepEqual({instance,started},active);
  return {instance,started};
}

async function setup() {
  const installed=await run(python,[installer,"--wheel",resolve(file),"--sha256",pin,"--initialize",
    "--app",app,"--home",home]);
  assert(installed.code===0 && !installed.err);
  for (const path of [app,home,launcher]) owners.set(path,identity(path,path!==launcher));
  initial=await appResult("--check");
  assert(initial.ok && !initial.target && !initial.network && !initial.migration &&
    initial.runs===0 && initial.deployments===0 && /^[a-f0-9]{16}$/.test(initial.controller_tag));
  assert(initial.wheel_sha256===pin.toLowerCase() && basename(file)==="labmoor-"+initial.version+"-py3-none-any.whl");
  stage="initial stopped status";
  const before=await appResult("--status");
  scope(before,"STOPPED");
  build=before.build;
  assert(!pending());
}

async function start() {
  assert(!active && !mayBeRunning && !browserOpen && !pending());
  origin=undefined;
  stopSent=false;
  mayBeRunning=true;
  const first=await appResult("--background","--no-open");
  active=online(first,false,["already","opened","launcher"]);
  assert(first.already===false && !instances.has(first.instance));
  instances.add(first.instance);
  const url=issued(first);
  online(await appResult("--status"),false);
  return url;
}

async function repeat(remembered) {
  const before=pending();
  const result=await appResult("--background","--no-open");
  online(result,remembered,["already","opened","launcher"]);
  assert(result.already===true && (result.opened??false)===false && !result.launcher);
  assert.deepEqual(pending(),before);
}

async function refused() {
  const before=pending();
  const result=await bound("--revisit","--no-open");
  assert(result.code!==0 && !result.out && /\bBROWSER_NOT_REMEMBERED\b/.test(result.err));
  const reply=await cli("revisit","--no-open");
  assert(reply.code===3 && !reply.err);
  const failure=JSON.parse(reply.out);
  assert(failure.ok===false && failure.error.code==="BROWSER_NOT_REMEMBERED");
  online(await appResult("--status"),false);
  assert.deepEqual(pending(),before);
}

async function revisit() {
  assert(origin && !pending());
  const appReply=await appResult("--revisit","--no-open");
  const cliReply=cliResult(await cli("revisit","--no-open"));
  for (const reply of [appReply,cliReply]) {
    online(reply,true,["return_url","opened"]);
    assert(reply.return_url===origin+"/" && reply.opened===false && !pending());
  }
  return appReply.return_url;
}

// Exercise the real installed no-argument entry. Replace only the OS browser-opening call.
const intercept=String.raw`
import contextlib, io, json, re, runpy, sys, webbrowser
from unittest.mock import patch
sys.argv=sys.argv[1:]
def handoff(url,new,autoraise):
    assert re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/",url) and new==2 and autoraise
    return True
with patch.object(webbrowser,"open",side_effect=handoff) as opened:
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            runpy.run_path(sys.argv[0],run_name="__main__")
        except SystemExit as exc:
            assert exc.code==0
    assert opened.call_count==1
    print(json.dumps(opened.call_args.args[0]))
`;
async function doubleClick() {
  assert(origin && !pending());
  online(await appResult("--status"),true);
  assert(success(await run(interpreter,["-c",intercept,launcher]))===origin+"/");
  online(await appResult("--status"),true);
  assert(!pending());
}

const menu='.nav-foot button[data-action="browser-session"]';
const idle="#shell:not([aria-busy]) ";
async function ready(page,mode) {
  await page.locator(idle+menu+'[data-return-mode="'+mode+'"]').waitFor();
  await page.locator(idle+'.workspace .toolbar button[data-action="reload"]').waitFor();
  assert(page.url()===origin+"/" && !pending());
  assert(await page.locator(".local-workspace").count()===0);
}

async function remember(page) {
  await page.locator(menu).click();
  const dialog=page.locator("#dialog[open]"),confirm=dialog.locator(".primary");
  assert((await confirm.innerText()).trim()==="记住此浏览器");
  assert((await dialog.innerText()).includes("共享设备"));
  await confirm.click();
  await dialog.waitFor({state:"hidden"});
  await ready(page,"remembered");
}

async function visit(page,mode,url=null) {
  const pairing=url?.startsWith("file:")??false;
  const before=pairs,reads=actions,ops=[];
  const track=request=>{
    if (request.url()===origin+"/v1/session") ops.push(request.postDataJSON().op);
  };
  page.on("request",track);
  try {
    if (url) {
      assert(url===(pairing?pending()?.url:origin+"/"));
      await page.goto(url,{waitUntil:"commit"});
    } else await page.reload();
    if (mode==="tab" || mode==="remembered") {
      await ready(page,mode);
      assert(actions>reads);
      if (mode==="remembered" && url) assert.deepEqual(ops,["challenge","resume"]);
    } else {
      const warning=page.locator(idle+'.welcome [role="alert"]');
      await warning.waitFor();
      const message=await warning.innerText();
      assert(mode==="SESSION_REQUIRED"?message.includes("没有有效会话"):message.includes("授权已失效"));
      assert(await page.locator("#shell [data-action],#shell form,.workspace").count()===0);
      assert(page.url()===origin+"/" && actions===reads);
    }
    assert(pairs===before+Number(pairing));
  } finally {
    page.off("request",track);
  }
}

// Learn the ephemeral origin only from Chromium's first navigation out of the verified launcher.
async function profile(name,test) {
  assert(!browserOpen);
  const context=await chromium.launchPersistentContext(join(base,name),{
    headless:true,chromiumSandbox:true,executablePath,env,timeout:30000,locale:"zh-CN",
    viewport:{width:1440,height:960},acceptDownloads:false,serviceWorkers:"block",
    args:["--disable-background-networking","--disable-component-update","--disable-sync",
      "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
  });
  browserOpen=true;
  const browser=context.browser();
  try {
    context.setDefaultTimeout(15000);
    const version=browser?.version();
    assert(/^\d+(\.\d+){2,3}$/.test(version));
    browserVersion??=version;
    assert(version===browserVersion);
    for (const page of context.pages()) assert(page.url()==="about:blank");
    context.on("weberror",()=>errors++);
    context.on("dialog",dialog=>{errors++;void dialog.dismiss().catch(()=>{});});
    await context.route("**/*",async route=>{
      try {
        const request=route.request(),url=new URL(request.url());
        if (url.protocol==="file:") {
          assert(url.href===pending()?.url && request.method()==="GET");
        } else {
          assert(url.protocol==="http:" && url.hostname==="127.0.0.1" && Number(url.port)>=1024 &&
            !url.username && !url.password && !url.search);
          if (!origin) {
            assert(request.method()==="GET" && request.isNavigationRequest() && url.pathname==="/" && pending());
            origin=url.origin;
          }
          assert(url.origin===origin);
          if (request.method()==="POST") {
            assert(["/v1/pair","/v1/session","/v1/action"].includes(url.pathname));
            if (url.pathname==="/v1/action") {
              assert(request.postDataJSON().action==="index");
              actions++;
            }
            if (url.pathname==="/v1/pair") pairs++;
          } else assert(request.method()==="GET" && !url.pathname.startsWith("/v1/"));
        }
        await route.continue();
      } catch {
        errors++;
        await route.abort().catch(()=>{});
      }
    });
    await test(await context.newPage());
    for (const page of context.pages()) await page.close();
    assert(context.pages().length===0);
  } finally {
    await context.close();
    assert(!browser?.isConnected());
    browserOpen=false;
  }
  assert(errors===0);
}

async function stopped() {
  assert(!browserOpen);
  scope(await appResult("--status"),"STOPPED");
  assert(!pending());
  assert.deepEqual(await appResult("--check"),initial);
  active=null;
  mayBeRunning=false;
}

async function stop(remembered) {
  assert(active && mayBeRunning && !stopSent && !browserOpen);
  await sleep(500);
  online(await appResult("--status"),remembered);
  stopSent=true;
  const reply=await appResult("--stop");
  scope(reply,"STOPPED",["instance"]);
  assert(reply.instance===active.instance);
  await stopped();
}

async function exercise() {
  stage="background launch and idempotent start";
  const first=await start();
  await repeat(false);
  stage="refused revisit preserves first pairing";
  await refused();
  stage="private browser and opt-in";
  await profile("personal",async page=>{
    await visit(page,"tab",first);
    await refused();
    await visit(page,"tab");
    await remember(page);
  });
  if (longTest) {
    assert(!browserOpen && active && !pending());
    stage="real idle interval";
    const interval=8*3600+120,since=process.hrtime.bigint(),utc=Date.now();
    console.log(JSON.stringify({version:initial.version,installed:true,browsersClosed:true,
      idleSince:new Date(utc).toISOString(),resumeAfter:new Date(utc+interval*1000).toISOString()}));
    await sleep(interval*1000);
    idleSeconds=Number((process.hrtime.bigint()-since)/1000000000n);
    assert(idleSeconds>8*3600 && Date.now()-utc>8*3600*1000);
    ownRoot();
    online(await appResult("--status"),true);
    assert(!pending());
  }
  stage="return after full browser shutdown";
  await repeat(true);
  const url=await revisit();
  await doubleClick();
  stage="unrelated browser profile";
  await profile("separate",page=>visit(page,"SESSION_REQUIRED",url));
  stage="remembered browser resumes without another pairing";
  let replacement;
  await profile("personal",async page=>{
    await visit(page,"remembered",url);
    stage="explicit replacement revokes an open tab";
    await page.waitForLoadState("networkidle");
    online(await appResult("--status"),true);
    await sleep(250);
    const reply=await appResult("--pair","--no-open");
    online(reply,false,["launcher","opened"]);
    replacement=issued(reply);
    await visit(page,"BROWSER_CHANGED");
  });
  stage="revoked profile stays locked after closing Chromium";
  await refused();
  await profile("personal",async page=>{
    await visit(page,"BROWSER_CHANGED",url);
    await visit(page,"tab",replacement);
    await remember(page);
  });
  assert(await revisit()===url);
  stage="stop and confirm the original instance";
  await stop(true);
  stage="independent restart with new pairing";
  const fresh=await start();
  await refused();
  await profile("fresh",page=>visit(page,"tab",fresh));
  stage="restart does not inherit a remembered profile";
  await profile("personal",page=>visit(page,origin+"/"===url?"BROWSER_CHANGED":"SESSION_REQUIRED",origin+"/"));
  stage="final stop and offline installation check";
  await stop(false);
  assert(!errors && pairs===3 && names.size===3 && instances.size===2);
}

async function cleanup() {
  assert(!browserOpen);
  ownRoot();
  if (mayBeRunning) {
    await sleep(750);
    const status=await appResult("--status");
    if (status.service==="ONLINE") {
      // A failed display assertion must not leave an identifiable test service behind.
      // Bind cleanup to this private root, build and instance. Never repeat an uncertain stop.
      assert(!stopSent && status.controller_tag===initial.controller_tag && status.build===build);
      assert(/^[a-f0-9]{32}$/.test(status.instance) && (!active || status.instance===active.instance));
      stopSent=true;
      const reply=cliResult(await cli("stop","--instance",status.instance));
      scope(reply,"STOPPED",["instance"]);
      assert(reply.instance===status.instance);
    } else {
      // A failed or unanswered start may still be taking the lock. Never remove such a root.
      assert(status.service==="STOPPED" && active);
    }
    await stopped();
  }
  assert(!mayBeRunning && !active);
  ownRoot();
  rmSync(base,{recursive:true,maxRetries:8,retryDelay:150});
}

let cleaned=false;
try {
  try {
    await setup();
    await exercise();
    stage="cleanup";
  } finally {
    await cleanup();
    cleaned=true;
  }
  console.log(JSON.stringify({version:initial.version,chromium:browserVersion,installed:true,
    instances:instances.size,pairs,idleSeconds,idempotentStart:true,rememberedAfterExit:true,cliReturn:true,
    launcherHandoff:true,separateProfileLocked:true,repaired:true,restarted:true,stopped:true,cleaned}));
} catch {
  // No launcher names, browser URLs, session data, child output or tracebacks in operator logs.
  console.error("Research background check failed during "+stage+". "+
    (cleaned?"Temporary files removed.":"Cleanup unconfirmed. Retain private temporary directory "+basename(base)+"."));
  process.exitCode=1;
}
