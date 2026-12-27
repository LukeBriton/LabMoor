/** Actual loopback research workbench and isolated synthetic protocol peer.
 * LABMOOR_TEST_PYTHON=/path/to/python node tools/check-recovery.mjs --source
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

const fixture=String.raw`
import json,sys
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
repo=Path(sys.argv[1]).resolve()
if sys.argv[2]=="source":
    sys.path.insert(0,str(repo/"src"))
import labmoor
file=Path(labmoor.__file__).resolve()
if sys.argv[2]=="source":
    assert file==repo/"src/labmoor/__init__.py"
else:
    dist=metadata.distribution("labmoor")
    assert dist.read_text("WHEEL") and dist.version==labmoor.__version__
    assert file==Path(dist.locate_file("labmoor/__init__.py")).resolve()
    assert file.is_relative_to(Path(sys.prefix).resolve()) and repo/"src" not in file.parents
    if sys.argv[3]:
        support=Path(sys.argv[3])
        assert support.is_absolute() and (support/"pytest/__init__.py").is_file()
        sys.path.append(str(support))
sys.path.insert(0,str(repo/"tests"))
from test_research_control import Local,transport
from test_research_budget import alias
from test_research_reading import finish
from test_workbench_http import live
from datetime import timedelta
from labmoor import state
from labmoor.execution import codec
from labmoor.private import Problem,encode
from labmoor.research import access,control,recovery,records

def start(peer,tag):
    peer.live=True
    peer.events=[]
    peer.pending=False
    peer.mode="lose-submit" if tag=="lost" else ""
    peer.input.update(argv=["private-argument-"+tag],cpu=1,memory_mib=64)
    with patch.object(transport,"_run",side_effect=peer.receive):
        plan,confirm,grant=peer.prepare()
        key=plan["run"]
        if tag in ("unsent","preparing"):
            with access.writer(peer.home):
                control.reservation(peer.home, plan["id"], confirm, grant)
            if tag=="unsent":
                control.abandon_unsent(peer.home,key)
        elif tag=="lost":
            try:
                control.apply(peer.home,plan["id"],confirm,grant)
                assert False
            except Problem as failure:
                assert failure.code=="SSH_TIMEOUT"
        else:
            control.apply(peer.home,plan["id"],confirm,grant)
            if tag=="terminal":
                finish(peer,key)
            if tag=="cancel":
                control.recover(peer.home,key,"cancel",peer.recovery(key))
    return key

with TemporaryDirectory(prefix="lm-recovery-") as tmp:
    peer=Local(Path(tmp))
    other=alias(peer,same=False)
    for worker in (peer,other):
        with patch.object(transport,"_run",side_effect=worker.receive):
            worker.setup()
    home=peer.home
    def state_of_ledger():
        with records.transaction(home) as db:
            return encode([records.reservations(db),[records.load(db,key) for key in records.keys(db)]])
    def signal(value):
        print(json.dumps(value),flush=True)
    def wait_for(value):
        assert sys.stdin.readline().strip()==value
    with patch.object(transport,"_run",side_effect=AssertionError) as network, live(home) as app:
        signal(dict(uri=app.session.launcher.as_uri(),origin=app.origin))
        wait_for("populate")
        network.assert_not_called()
    terminal=start(other,"terminal")
    unsent=start(other,"unsent")
    oldest=start(peer,"oldest")
    preparing=start(peer,"preparing")
    running=start(other,"running")
    drift=start(other,"drift")
    cancel=start(other,"cancel")
    lost=start(other,"lost")
    peer.report=dict(peer.report,node=dict(peer.node,boot=codec.identifier()))
    peer.update()
    with patch.object(transport,"_run",side_effect=AssertionError) as network, live(home) as app:
        before=state_of_ledger()
        data=recovery.inspect(home,{})
        assert data["total"]==8 and data["held"]==6
        assert data["items"][-1]["changes"]==["BOOT_CHANGED"]
        assert data["items"][-1]["next_step"]=="REVIEW_IDENTITY"
        assert data["items"][1]["next_step"]=="VERIFY_CANCEL"
        signal(dict(uri=app.session.launcher.as_uri(),origin=app.origin,terminal=terminal,
                    unsent=unsent,oldest=oldest,preparing=preparing,cancel=cancel,lost=lost,
                    running=running,drift=drift,unknown=codec.identifier()))
        wait_for("expire")
        assert state_of_ledger()==before
        with patch.object(state,"now",return_value=state.now()+timedelta(seconds=120)):
            signal("expired")
            wait_for("cursor")
        assert state_of_ledger()==before
        # An independent change in this disposable ledger after rendering page one.
        control.abandon_unsent(home,preparing)
        before=state_of_ledger()
        signal("advanced")
        wait_for("damage")
        assert state_of_ledger()==before
        # Simulate lost evidence outside the browser's control.
        with records.transaction(home) as db:
            db.execute("DELETE FROM research_runs WHERE id=?",(oldest,))
        signal("damaged")
        wait_for("done")
        network.assert_not_called()
`;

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

const child=spawn(python,["-I","-B","-X","utf8","-c",fixture,root,wheel?"wheel":"source",
  process.env.LABMOOR_TEST_SUPPORT || ""],{
  cwd:root,windowsHide:true,stdio:["pipe","pipe","pipe"]
});
let stage="fixture",browser,errors=0;
child.stderr.on("data",()=>errors++);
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
async function open({uri,origin}) {
  assert.match(origin,/^http:\/\/127\.0\.0\.1:[0-9]+$/);
  assert.equal(new URL(uri).protocol,"file:");
  const page=await browser.newPage({viewport:{width:1440,height:960},locale:"zh-CN"});
  page.setDefaultTimeout(12000);
  page.on("pageerror",()=>errors++);
  page.on("dialog",async d=>{ errors++; await d.dismiss(); });
  await page.route("**/*",async route=>{
    const req=route.request();
    const url=req.url();
    if (url!==uri && new URL(url).origin!==origin) { errors++; return route.abort(); }
    if (url===origin+"/v1/action") {
      const {action,args}=req.postDataJSON();
      if (!["index","detail","recovery"].includes(action)) { errors++; return route.abort(); }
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

const ready=(page,selector)=>page.locator("#shell:not([aria-busy]) "+selector).first().waitFor();
const click=(page,key)=>page.locator('button[data-action="'+key+'"]:visible').first().click();
async function screen(page,key) {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  for (const card of await page.locator(".recovery,.recovery-row,.recovery-one,.recovery-proof").all())
    assert(await card.evaluate(node=>node.scrollWidth<=node.clientWidth+1));
  const folder=process.env.LABMOOR_TEST_SHOTS;
  if (folder) await page.screenshot({path:join(folder,"recovery-"+key+".png"),fullPage:true});
}
async function submit(page,run) {
  const field=page.locator("#recovery-run");
  await field.fill(run);
  await field.press("Enter");
}
async function data(page) {
  const text=await page.locator(".recovery-proof pre").textContent();
  assert.doesNotMatch(text,/private-argument|example|fixture|\.invalid|run\.py|known_hosts|https?:|[/\\]/);
  return JSON.parse(text);
}
async function item(page,run) {
  await ready(page,'.recovery-one a[href="#detail/'+run+'"]');
  const body=await data(page);
  assert.equal(body.scope,"ONE");
  assert.deepEqual(body.items.map(row=>row.run),[run]);
  assert.equal(await page.locator(".recovery-stages li").count(),6);
  assert.equal(await page.locator(".recovery-one code").first().innerText(),run);
  return body.items[0];
}

async function refresh(page) {
  const response=page.waitForResponse(r=>r.url().endsWith("/v1/action") &&
    r.request().postDataJSON().action==="recovery");
  await click(page,"reload");
  await (await response).finished();
  await ready(page,".recovery");
}
const nav=page=>page.locator('.nav-item[href="#recovery"]');
const back=page=>page.locator('main a[href="#recovery"]');

try {
  const empty=await advance();
  stage="pair isolated empty ledger";
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM});
  const initial=await open(empty);
  await nav(initial).click();
  await ready(initial,".recovery-list .empty");
  assert.equal((await data(initial)).held,0);
  assert.match(await initial.locator(".recovery-list .empty").innerText(),/没有仍预留/);
  await initial.close();

  stage="pair populated ledger";
  const ids=await advance("populate");
  const page=await open(ids);
  await page.clock.install({time:new Date()});
  calls.length=0;
  await nav(page).focus();
  await nav(page).press("Enter");
  await ready(page,".recovery-list");
  const rows=page.locator(".recovery-row");
  assert.equal(await rows.count(),6);
  const first=await data(page);
  assert.equal(first.format,"research-recovery-1");
  assert.equal(first.network,false);
  assert.equal(first.scope,"HELD");
  assert.equal(first.total,8);
  assert.equal(first.held,6);
  assert.deepEqual([first.cpu,first.memory_mib,first.gpu_slots],[6,384,0]);
  assert.deepEqual(first.items.map(row=>row.run),[ids.lost,ids.cancel,ids.drift,ids.running,ids.preparing,ids.oldest]);
  assert.match(await rows.first().innerText(),/观测不可达/);
  assert.match(await rows.nth(1).innerText(),/已请求取消/);
  assert.match(await rows.nth(1).innerText(),/不代表已取消/);
  assert.match(await rows.last().innerText(),/启动身份变化.*仍保留/);
  assert.match(await rows.nth(4).innerText(),/未越过发送围栏/);
  assert.equal(await page.evaluate(()=>document.activeElement.id),"main");
  assert(await page.locator('[data-action="recovery-next"]').isDisabled());
  await screen(page,"list");

  stage="fast navigation supersedes a delayed read";
  let release;
  const pending=new Promise(resolve=>{ release=resolve; });
  intercept={action:"recovery",send:async route=>{ await pending; await route.continue(); }};
  await rows.first().locator("a").first().click();
  await page.locator('#shell[aria-busy="true"]').waitFor();
  await rows.nth(1).locator("a").first().click();
  await page.waitForURL("**/#recovery/"+ids.cancel);
  release();
  await item(page,ids.cancel);
  assert.deepEqual(calls.slice(-2).map(c=>c.args.run),[ids.lost,ids.cancel]);
  await back(page).click();
  await ready(page,".recovery-list");

  stage="pagination and keyboard";
  await page.locator("#recovery-limit").selectOption("5");
  await ready(page,'[data-action="recovery-next"]:enabled');
  assert.equal((await data(page)).next,ids.preparing);
  await page.locator('[data-action="recovery-next"]').press("Enter");
  await ready(page,'[data-action="recovery-prev"]:enabled');
  assert.deepEqual(calls.at(-1),{action:"recovery",args:{before:ids.preparing,limit:5}});
  assert.equal(await rows.count(),1);
  const second=await data(page);
  assert.deepEqual([second.held,second.total,second.cpu,second.memory_mib],[6,8,6,384]);
  assert.equal(second.items[0].run,ids.oldest);
  await rows.first().getByRole("link",{name:/核对证据/}).press("Enter");
  const old=await item(page,ids.oldest);
  assert.equal(old.next_step,"REVIEW_IDENTITY");
  assert.deepEqual(old.changes,["BOOT_CHANGED"]);
  assert.equal(old.held,true);
  assert.match(await page.locator(".recovery-one").innerText(),/部署变化/);
  assert.match(await page.locator(".recovery-one").innerText(),/已放行发送/);
  await screen(page,"one");
  assert(calls.every(call=>call.action==="recovery"));

  stage="original detail and return";
  await page.locator('.recovery-one a[href="#detail/'+ids.oldest+'"]').click();
  await ready(page,'main a[href="#recovery/'+ids.oldest+'"]');
  assert.deepEqual(calls.slice(-2).map(c=>c.action),["index","detail"]);
  await page.locator('main a[href="#recovery/'+ids.oldest+'"]').first().click();
  await item(page,ids.oldest);
  await back(page).click();
  await ready(page,'[data-action="recovery-prev"]:enabled');
  assert.equal((await data(page)).items[0].run,ids.oldest);
  await click(page,"recovery-prev");
  await ready(page,'[data-action="recovery-next"]:enabled');
  calls.length=0;

  stage="node to reservation";
  await page.locator('.nav-item[href="#nodes"]').click();
  await ready(page,'.reservations a[href^="#recovery/"]');
  const jump=page.locator('.reservations a[href^="#recovery/"]').first();
  const key=(await jump.getAttribute("href")).slice("#recovery/".length);
  await jump.click();
  await item(page,key);
  await back(page).click();
  await ready(page,'[data-action="recovery-next"]:enabled');
  calls.length=0;

  stage="narrow screen, time zone, and manual lookup";
  await click(page,"theme");
  await page.setViewportSize({width:390,height:844});
  await screen(page,"list-dark-390");
  await submit(page,ids.terminal);
  const done=await item(page,ids.terminal);
  assert.equal(done.proof,"TERMINAL");
  assert.equal(done.execution,"SUCCEEDED");
  assert.equal(done.held,false);
  assert.equal(await page.locator(".recovery-stages li.recorded").count(),6);
  assert.deepEqual(calls,[{action:"recovery",args:{run:ids.terminal}}]);
  await page.locator(".recovery-proof summary").press("Enter");
  await ready(page,".recovery-proof[open] pre");
  await page.locator("#recovery-run").fill(ids.unsent);
  const stamp=await page.locator(".recovery-intro time").innerText();
  await click(page,"zone");
  assert.equal(await page.locator("#recovery-run").inputValue(),ids.unsent);
  assert.notEqual(await page.locator(".recovery-intro time").innerText(),stamp);
  assert.equal(await page.locator(".recovery-proof[open]").count(),1);
  assert.equal(calls.length,1);
  await screen(page,"terminal-dark-390");
  await submit(page,ids.unsent);
  const unused=await item(page,ids.unsent);
  assert.equal(unused.proof,"UNSENT");
  assert.equal(unused.storage_bytes,"0");
  assert.match(await page.locator(".recovery-one").innerText(),/0 B/);
  await submit(page,ids.cancel);
  const cancel=await item(page,ids.cancel);
  assert.equal(cancel.control,"CANCEL_REQUESTED");
  assert.equal(cancel.held,true);
  assert.match(await page.locator(".recovery-advice").innerText(),/不代表已取消/);
  await screen(page,"cancel-dark-390");

  stage="failed lookup and retry";
  const count=calls.length;
  await submit(page,ids.unsent+"-extra");
  await submit(page,"wrong");
  assert.equal(calls.length,count);
  assert(await page.locator("#recovery-run:invalid").count());
  await submit(page,ids.unknown);
  await ready(page,'.recovery [role="alert"]');
  assert.match(await page.locator(".recovery").innerText(),/UNKNOWN_RESEARCH_RUN/);
  assert.equal(await page.locator(".recovery-proof,.recovery-row,.recovery-summary").count(),0);
  await screen(page,"error-dark-390");
  await click(page,"recovery-first");
  await ready(page,'[data-action="recovery-next"]:enabled');

  stage="browser-only time passage and real server stale observation";
  const before=calls.length;
  await page.clock.fastForward(61000);
  await ready(page,"#recovery-age:not([hidden])");
  assert.equal(calls.length,before);
  stage="real backend with advanced observation age";
  assert.equal(await advance("expire"),"expired");
  await refresh(page);
  assert.match(await rows.nth(2).innerText(),/观测过期/);
  assert.equal((await data(page)).items[2].observation,"STALE");

  stage="cursor became terminal";
  assert.equal(await advance("cursor"),"advanced");
  await click(page,"recovery-next");
  await ready(page,'[data-action="recovery-prev"]:enabled');
  assert.equal(await rows.count(),1);
  assert.equal((await data(page)).items[0].run,ids.oldest);
  assert.equal((await data(page)).held,5);
  await click(page,"recovery-first");
  await ready(page,'[data-action="recovery-prev"]:disabled');
  assert.equal(await rows.count(),5);
  assert(calls.every(call=>call.action==="recovery"));

  stage="substituted large wire count and malformed reply";
  const wire=await data(page);
  const substitute=body=>({action:"recovery",send:route=>route.fulfill({json:{result:body}})});
  wire.items[0].storage_bytes="9007199254740993";
  intercept=substitute(wire);
  await refresh(page);
  assert.match(await rows.first().innerText(),/9007199254740993 B/);
  await screen(page,"wide-count-390");
  intercept=substitute({...wire,items:[]});
  await refresh(page);
  await ready(page,'.recovery [role="alert"]');
  assert.equal(await rows.count(),0);
  assert.doesNotMatch(await page.locator(".recovery").innerText(),/没有仍预留|0 项/);
  wire.items[0].private_label="not-listed";
  intercept=substitute(wire);
  await refresh(page);
  assert.doesNotMatch(await page.locator(".recovery").innerText(),/not-listed/);
  assert.equal(await page.locator(".recovery-proof").count(),0);
  await refresh(page);
  assert.equal(await rows.count(),5);

  stage="independent access after simulated dashboard outage";
  await page.setViewportSize({width:1440,height:960});
  intercept={action:"index",send:route=>route.abort()};
  await page.locator(".brand").click();
  await ready(page,".local-review");
  calls.length=0;
  await click(page,"recover-local");
  await ready(page,".recovery-row");
  assert.deepEqual(calls,[{action:"recovery",args:{limit:5}}]);
  intercept={action:"index",send:route=>route.fulfill({json:{result:{}}})};
  await page.locator(".brand").click();
  await ready(page,".local-review");
  await page.goBack();
  await ready(page,".recovery-row");
  await page.reload();
  await ready(page,".recovery-row");
  assert.deepEqual(calls.at(-1),{action:"recovery",args:{limit:10}});

  stage="real missing ledger row";
  assert.equal(await advance("damage"),"damaged");
  await refresh(page);
  await ready(page,'.recovery [role="alert"]');
  assert.match(await page.locator(".recovery").innerText(),/读取失败不表示没有预留/);
  assert.equal(await page.locator(".recovery-proof,.recovery-row,.recovery-summary").count(),0);
  await page.locator(".brand").click();
  await ready(page,".local-review");
  await click(page,"recover-local");
  await ready(page,'.recovery [role="alert"]');
  assert.equal(await page.locator(".recovery-summary").count(),0);
  assert.equal(intercept,null);

  stage="read-only invariants";
  await browser.close();
  browser=null;
  child.stdin.end("done\n");
  assert.equal(await bounded(exit,15000),0);
  assert.equal(errors,0);
  console.log("Research recovery passed · %s · real loopback, synthetic records · 1440 + 390 px",wheel?"wheel":"source");
  console.log("Browser simulations · time, delayed read, large count, malformed packet, index outage.");
} catch (err) {
  const line=err.stack?.match(/check-recovery\.mjs:(\d+)/)?.[1] || "?";
  console.error("Recovery failed during %s at line %s",stage,line);
  process.exitCode=1;
} finally {
  if (browser) await browser.close().catch(()=>{});
  if (!child.stdin.writableEnded) child.stdin.end();
  await bounded(exit,5000).catch(()=>child.kill());
}
