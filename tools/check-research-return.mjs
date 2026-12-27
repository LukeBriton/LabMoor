/** Launch two independent research workbench processes and restart real headless Chromium.
 * LABMOOR_TEST_PYTHON=/absolute/python node tools/check-research-return.mjs --source
 * Or use --wheel FILE --sha256 SHA for an independently trusted, disposable App/workbench.py.
 * No existing application, controller or browser profile is an input.
 */
import {strict as assert} from "node:assert";
import {execFile,spawn} from "node:child_process";
import {existsSync,lstatSync,mkdtempSync,readdirSync,realpathSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {basename,dirname,isAbsolute,join,resolve} from "node:path";
import {createInterface} from "node:readline";
import {setTimeout as sleep} from "node:timers/promises";
import {fileURLToPath,pathToFileURL} from "node:url";

const [mode,file,flag,pin]=process.argv.slice(2);
const python=process.env.LABMOOR_TEST_PYTHON,executablePath=process.env.LABMOOR_CHROMIUM;
const local=path=>path && isAbsolute(path) && !/^[/\\]{2}/.test(path);
const installed=mode==="--wheel" && process.argv.length===6 && file && local(resolve(file)) &&
  /^labmoor-[0-9a-z.]+-py3-none-any\.whl$/.test(basename(file)) &&
  flag==="--sha256" && /^[0-9a-fA-F]{64}$/.test(pin);
if (!(installed || (mode==="--source" && process.argv.length===3)) || !local(python) ||
    !local(tmpdir()) || (executablePath && !local(executablePath)) || process.env.DEBUG ||
    process.env.PWDEBUG || process.env.NODE_DEBUG || process.env.NODE_DEBUG_NATIVE) {
  console.error("Choose --source or --wheel FILE --sha256 SHA with LABMOOR_TEST_PYTHON and no debug logging.");
  process.exit(2);
}
const {chromium}=await import("playwright-core");
const src=fileURLToPath(new URL("../src",import.meta.url));
const installer=fileURLToPath(new URL("install-local.py",import.meta.url));
// Expand a Windows short TEMP name before deriving the bound root or browser URI.
const temp=realpathSync.native(tmpdir());
const base=mkdtempSync(join(temp,"lm-research-return-"));
const owner=lstatSync(base,{bigint:true});
const app=join(base,"应用 & App"),home=join(base,"研究 & 回访");
const launcher=join(app,"workbench.py"),sessions=join(home,"research","sessions");
const interpreter=installed?join(app,process.platform==="win32"?"Scripts/python.exe":"bin/python"):python;
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,TEMP:base,TMP:base,
  TMPDIR:base,LC_ALL:"C.UTF-8",PIP_NO_INDEX:"1"});
const options={env,cwd:base,windowsHide:true};
const flags=["-I","-B","-X","utf8"];
let stage="initializing",version,browserVersion,origin,errors=0,pairs=0,closed=true;

// Collect only the OS open request on a private pipe. Ctrl+C is delivered inside
// this foreground process on parent shutdown. Its real server owns all cleanup.
const entry=String.raw`
import _thread, os, re, runpy, sys, threading, webbrowser
from pathlib import Path
from unittest.mock import patch
base=Path.cwd().resolve()
role,edition,home,program,*args=sys.argv[1:]
home=Path(home)
assert base.name.startswith("lm-research-return-") and home.parent==base
assert sys.flags.isolated and sys.dont_write_bytecode and not sys.stdin.isatty()
if edition=="source":
    sys.path.insert(0,program)
import labmoor
package=Path(labmoor.__file__).resolve()
if edition=="source":
    assert package==Path(program)/"labmoor"/"__init__.py"
else:
    assert package.is_relative_to(Path(sys.prefix).resolve())
attempts=0
def handoff(url, new, autoraise):
    global attempts
    assert role=="primary" and new==2 and autoraise
    if url.startswith("file:"):
        (page,)=(home/"research"/"sessions").glob("open-*.html")
        assert page.as_uri()==url
        print("paired",labmoor.__version__,flush=True)
    else:
        assert re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/",url)
        attempts+=1
        # Reject only the second clean handoff. Later returns must still work.
        if attempts==2:
            print("failed",url,flush=True)
            return False
        print("returned",url,flush=True)
    return True
def close():
    os.read(0,1)
    _thread.interrupt_main()
if role=="primary":
    threading.Thread(target=close,daemon=True).start()
with patch.object(webbrowser,"open",handoff):
    if edition=="app":
        sys.argv=[program,*args]
        runpy.run_path(program,run_name="__main__")
    else:
        sys.argv=["labmoor","--home",str(home),*(args if role=="init" else ["workbench",*args])]
        runpy.run_module("labmoor",run_name="__main__")
`;
function command(role,args=[],cli=false) {
  const edition=installed?(cli?"cli":"app"):"source";
  return [...flags,"-c",entry,role,edition,home,installed?launcher:src,...args];
}

async function run(program,args,cwd=base) {
  return new Promise((resolve,reject)=>{
    const child=execFile(program,args,{...options,cwd,timeout:60000,maxBuffer:131072,encoding:"utf8"},(err,out,stderr)=>{
      if (err && (!Number.isInteger(err.code) || err.signal || err.killed)) reject(new Error("child"));
      else resolve({code:err?.code??0,out:out.trim(),err:stderr.trim()});
    });
    child.stdin?.end();
  });
}

function pending() {
  if (!existsSync(sessions)) return null;
  const names=readdirSync(sessions).filter(name=>name.startsWith("open-"));
  if (!names.length) return null;
  assert(names.length===1 && /^open-[0-9a-f]{16}\.html$/.test(names[0]));
  const file=join(sessions,names[0]);
  assert(lstatSync(file).isFile());
  return pathToFileURL(file).href;
}

let initial;
async function checkInstallation() {
  const checked=await run(interpreter,command("secondary",["--check"]));
  if (checked.code || checked.err) {
    const detail=/^Invalid installation or controller\. (CONTROLLER_BUSY|CONTROLLER_CHANGED|INSTALLED_FILES_INVALID|LAUNCHER_CHANGED|WHEEL_CHANGED|BINDING_CHANGED|APP_VERSION)$/.exec(checked.err);
    const frame=[...checked.err.matchAll(/File "<string>", line ([0-9]{1,3})/g)].at(-1);
    const category=/(AssertionError|AttributeError|ValueError|OSError|ModuleNotFoundError|UnicodeEncodeError)/.exec(checked.err);
    stage="bound offline check ("+checked.code+", "+(detail?.[1]??category?.[1]??"unknown")+
       ", "+(frame?.[1]??"no frame")+")";
  }
  const report=JSON.parse(checked.out);
  assert(checked.code===0 && !checked.err && report.ok && report.runs===0 && report.deployments===0);
  assert(report.wheel_sha256===pin.toLowerCase() && !report.target && !report.network);
  return report;
}

async function setup() {
  if (installed) {
    stage="disposable installation";
    const result=await run(python,[...flags,installer,"--wheel",resolve(file),"--sha256",pin,
      "--initialize","--app",app,"--home",home]);
    if (result.code || result.err) {
      const detail=/^Installation stopped\. (APP_CHECK_FAILED|INITIALIZATION_FAILED|VENV_FAILED|PIP_REQUIRED|CONTROLLER_UNAVAILABLE|INSTALLED_FILES_INVALID|PACKAGE_CONFLICT|OFFLINE_INSTALL_FAILED|UNSAFE_WHEEL)$/.exec(result.err);
      stage+=" ("+result.code+", "+(detail?.[1]??"unexpected output")+")";
      assert.fail();
    }
    stage="check bound application";
    initial=await checkInstallation();
    version=initial.version;
  } else {
    const created=await run(interpreter,command("init",["research","init","--json"]));
    assert(!created.code && !created.err && JSON.parse(created.out).ok);
  }
  stage="installed ledger";
  assert(lstatSync(join(home,"execution","ledger.sqlite3")).isFile());
  assert(!pending());
}

async function waitFor(check,seconds=15) {
  const start=Date.now();
  while (!check()) {
    assert(Date.now()-start<seconds*1000);
    await sleep(40);
  }
}

let returns=0,failed=0,fallbacks=0,notRemembered=0,actions=0,sessionCalls=0;
async function foreground(test,args=[],cli=false) {
  stage=args[0]||"primary launch";
  origin=undefined;
  const manual=args.includes("--no-open");
  const child=spawn(interpreter,command("primary",args,cli),{...options,stdio:["pipe","pipe","pipe"]});
  closed=false;
  let stopped=false,code,normal=false,launchers=0;
  child.on("error",()=>errors++);
  child.on("close",value=>{code=value;stopped=true;closed=true;});
  child.stdin.on("error",()=>errors++);
  createInterface({input:child.stderr}).on("line",line=>{
    const match=/^LabMoor (http:\/\/127\.0\.0\.1:\d{1,5}) · Ctrl\+C to close$/.exec(line);
    if (match && !origin) origin=match[1];
    else if (line==="No remembered browser. Use R + Enter to pair again.") notRemembered++;
    else if (origin && line==="Open in the remembered browser: "+origin+"/") fallbacks++;
    else if (manual && /^Open within 3 minutes under the private controller root research\/sessions\/open-[0-9a-f]{16}\.html$/.test(line)) launchers++;
    else errors++;
  });
  createInterface({input:child.stdout}).on("line",line=>{
    const pair=/^paired (\d+\.\d+\.\d+(?:\.dev\d+)?)$/.exec(line);
    if (pair && !manual && (!version || pair[1]===version)) {
      launchers++;
      version=pair[1];
    } else if (origin && line==="returned "+origin+"/") returns++;
    else if (origin && line==="failed "+origin+"/") failed++;
    else if (line==="closed true") normal=true;
    else errors++;
  });
  try {
    await waitFor(()=>stopped || errors || (origin && launchers));
    assert(!errors && !stopped && pending() && launchers===1);
    await test();
    assert(!stopped && !errors && launchers===1);
  } finally {
    if (!stopped) child.stdin.end("stop\n");
    await waitFor(()=>stopped);
    assert(code===0 && normal && !errors && readdirSync(sessions).length===0);
  }
}

const menu='.nav-foot [data-action="browser-session"]';
async function ready(page,mode) {
  const idle="#shell:not([aria-busy]) ";
  await page.locator(idle+menu+'[data-return-mode="'+mode+'"]').waitFor();
  await page.locator(idle+'.workspace .toolbar button[data-action="reload"]').waitFor();
  assert(await page.locator(".local-workspace").count()===0);
  assert(page.url()===origin+"/" && !pending());
}

async function toggle(page,remember) {
  await page.locator(menu).click();
  const dialog=page.locator("#dialog[open]"),ok=dialog.locator(".primary");
  assert((await ok.innerText()).trim()===(remember?"记住此浏览器":"取消记住"));
  await ok.click();
  await dialog.waitFor({state:"hidden"});
  await ready(page,remember?"remembered":"tab");
}

async function profile(name,run) {
  const context=await chromium.launchPersistentContext(join(base,name),{
    headless:true,chromiumSandbox:true,executablePath,env,timeout:30000,locale:"zh-CN",
    viewport:{width:1440,height:960},acceptDownloads:false,serviceWorkers:"block",
    args:["--disable-background-networking","--disable-component-update","--disable-sync",
      "--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"],
  });
  const browser=context.browser();
  try {
    context.setDefaultTimeout(12000);
    const version=browser?.version();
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
          assert(url.origin===origin && !url.username && !url.password && !url.search);
          if (request.method()==="POST") {
            assert(["/v1/pair","/v1/session","/v1/action"].includes(url.pathname));
            if (url.pathname==="/v1/action") {
              assert(request.postDataJSON().action==="index");
              actions++;
            }
            if (url.pathname==="/v1/session") sessionCalls++;
            if (url.pathname==="/v1/pair") pairs++;
          } else assert(request.method()==="GET" && !url.pathname.startsWith("/v1/"));
        }
        await route.continue();
      } catch {
        errors++;
        await route.abort().catch(()=>{});
      }
    });
    await run(await context.newPage());
    for (const page of context.pages()) await page.close();
    assert(context.pages().length===0);
  } finally {
    await context.close();
    assert(!browser?.isConnected());
  }
  assert(!errors && pairs===1 && !pending());
}

const missing="BROWSER_NOT_REMEMBERED",busy="CONTROLLER_BUSY",openFailed="BROWSER_OPEN_FAILED";
const hints={
  [missing]:"Use Remember this browser on the original page, or R + Enter in the original terminal to pair again and revoke other tabs.",
  [busy]:"Check the original workbench and terminal. Use O + Enter there to return.",
  [openFailed]:"Open the clean address printed in the original terminal in the remembered browser.",
};
async function refuse(expected,args=[],cli=false) {
  const before=pending(),count=returns;
  const misses=notRemembered+Number(expected===missing),failures=failed+Number(expected===openFailed);
  const reply=await run(interpreter,command("secondary",args,cli));
  const hint=args.length?"":hints[expected];
  if (installed && !cli) {
    if (args.length) {
      assert(expected===busy && reply.code===1 && !reply.out);
      assert(reply.err==="Invalid installation or controller. "+busy);
    } else {
      assert(reply.code===3 && !reply.out);
      assert(reply.err.replaceAll("\r\n","\n")===hint+"\nCannot return to workbench. "+expected);
    }
  } else {
    assert(reply.code===3 && reply.err===hint && reply.out.startsWith("error "));
    assert.deepEqual(JSON.parse(reply.out.slice(6)),{
      code:expected,message:"Cannot complete the operation.",retryable:false,
    });
  }
  await waitFor(()=>notRemembered>=misses && failed>=failures && fallbacks>=failures);
  assert(notRemembered===misses && failed===failures && fallbacks===failures);
  assert(before===pending() && count===returns && !errors);
}

async function revisit(cli=false,shortcut=false) {
  assert(!pending());
  const count=returns;
  // The installed shortcut is the normal second launch. Keep the command
  // literal and pass the Unicode directory via cwd, never a shell argument.
  const reply=!shortcut?await run(interpreter,command("secondary",[],cli)):
    process.platform==="win32"?
      await run(join(env.SystemRoot,"System32","cmd.exe"),["/d","/c","Open-LabMoor.cmd"],app):
      await run(join(app,"Open-LabMoor"),[],app);
  assert(reply.code===0 && reply.out==="revisited true" && !reply.err);
  await waitFor(()=>returns>count || errors);
  assert(returns===count+1 && !pending() && !errors);
}

async function locked(page) {
  const before=actions;
  await page.goto(origin+"/");
  await page.locator("#shell:not([aria-busy]) .welcome code").waitFor();
  assert((await page.locator('.welcome [role="alert"]').innerText())==="当前页签没有有效会话。");
  assert(await page.locator("#shell [data-action],#shell form,.workspace").count()===0);
  assert(page.url()===origin+"/" && actions===before);
}

async function exercise() {
  stage="before pairing";
  await refuse(missing);
  stage="first Chromium";
  await profile("personal",async page=>{
    await page.goto(pending(),{waitUntil:"commit"});
    await ready(page,"tab");
    stage="short session";
    await refuse(missing);
    await page.reload();
    await ready(page,"tab");
    stage="remember";
    await toggle(page,true);
  });
  stage="duplicate after Chromium exit";
  await revisit(false,installed);
  stage="remembered profile";
  await profile("personal",async page=>{
    const proofs=sessionCalls,reads=actions;
    await page.goto(origin+"/");
    await ready(page,"remembered");
    assert(sessionCalls===proofs+2 && actions>reads);
    stage="failed browser handoff";
    await refuse(openFailed);
    const declined=Date.now();
    stage="ineligible launches";
    await refuse(busy,["--no-open"]);
    if (installed) {
      await refuse(busy,["--check"]);
      await refuse(busy,["--no-open"],true);
    }
    await refuse(busy,["--port",new URL(origin).port],true);
    // Wait through the full notification window, then check for stray retries.
    await waitFor(()=>Date.now()-declined>=4200);
    assert(returns===1 && failed===1 && fallbacks===1 && !pending());
    stage="live tab after CLI return";
    await revisit(true);
    await page.reload();
    await ready(page,"remembered");
  });
  stage="empty profile";
  await profile("empty",locked);
  stage="return again";
  await revisit();
  await profile("personal",async page=>{
    await page.goto(origin+"/");
    await ready(page,"remembered");
    stage="forget";
    await toggle(page,false);
    await refuse(missing);
    await page.reload();
    await ready(page,"tab");
  });
  stage="forgotten after exit";
  await refuse(missing);
  await profile("personal",locked);
  assert(returns===3 && pairs===1 && failed===1 && fallbacks===1);
}

async function ownerControls() {
  // A manual opening must not advertise returns, even to a default launcher.
  await foreground(()=>refuse(busy),["--no-open"]);
  // Reuse its now released ephemeral port. This owner is explicitly addressed.
  const port=new URL(origin).port;
  await foreground(async()=>{
    assert(new URL(origin).port===port);
    await refuse(busy);
  },["--port",port],true);
  assert(returns===3 && failed===1 && fallbacks===1 && pairs===1 && notRemembered===4);
  if (installed) {
    stage="offline check after shutdown";
    assert.deepEqual(await checkInstallation(),initial);
  }
}

function cleanup() {
  assert(closed);
  const current=lstatSync(base,{bigint:true});
  assert(current.isDirectory() && !current.isSymbolicLink());
  assert(current.dev===owner.dev && current.ino===owner.ino);
  assert(realpathSync.native(base)===base && dirname(base)===temp && basename(base).startsWith("lm-research-return-"));
  rmSync(base,{recursive:true,maxRetries:8,retryDelay:150});
}

try {
  try {
    await setup();
    await foreground(exercise);
    await ownerControls();
    stage="cleanup";
  } finally {
    cleanup();
  }
  console.log(JSON.stringify({version,chromium:browserVersion,installed,shortcut:installed,rememberedAfterExit:true,
    emptyProfileLocked:true,forgottenLocked:true,returns,failed,pairs,ownerControls:true,cleaned:true}));
} catch {
  // Suppress all subprocess and browser details, including private launcher names.
  console.error("Research return check failed during "+stage+".");
  process.exitCode=1;
}
