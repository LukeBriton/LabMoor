/** Browser projection of real isolated research plans. No SSH or external sites.
 * node tools/check-stale-holds.mjs
 * LABMOOR_TEST_PYTHON=/installed/python node tools/check-stale-holds.mjs --require-wheel
 * The chosen interpreter needs the existing test dependency pytest.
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
const wheel=process.argv.includes("--require-wheel");
if (process.argv.slice(2).some(a=>a!=="--require-wheel") || wheel && !process.env.LABMOOR_TEST_PYTHON) {
  console.error("Choose source (default) or --require-wheel with LABMOOR_TEST_PYTHON.");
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
sys.path.insert(0,str(repo/"tests"))
from test_research_control import Local,transport
from test_research_stale_holds import observations,prepare
from test_workbench_http import live
from labmoor.private import encode
from labmoor.research import control,planning,provenance,records
with TemporaryDirectory(prefix="lm-availability-") as tmp:
    peer=Local(Path(tmp))
    with patch.object(transport,"_run",side_effect=peer.receive):
        peer.setup()
        other=prepare(peer)
        observations(other)
    with patch.object(transport,"_run",side_effect=AssertionError) as network:
        settings=dict(other.input,hosts=[peer.host.id,other.host.id],cpu=1,memory_mib=64)
        mixed=control.prepare(peer.home,settings)
        blocked=control.prepare(peer.home,other.input)
        assert mixed["ready"] and not blocked["ready"]
        raw=mixed["choice"]["candidates"][1]
        assert raw["available"]==dict(cpu=4,memory_mib=12288) and raw["reservations"]==[]
        with live(peer.home) as app:
            print(json.dumps(dict(uri=app.session.launcher.as_uri(),origin=app.origin,
                                  mixed=mixed["id"],blocked=blocked["id"])),flush=True)
            assert sys.stdin.readline().strip()=="verify"
        source,_=provenance.select(peer.home,settings,provenance.choice(mixed))
        with records.transaction(peer.home) as db:
            for plan in (mixed,blocked):
                assert encode(records.plan(db,plan["id"]))==encode(plan)
            planning.verify(peer.home,db,mixed,records.plan_digest(mixed),source)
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

const child=spawn(python,["-I","-B","-X","utf8","-c",fixture,root,wheel?"wheel":"source"],{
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
try {
  const {uri,origin,mixed,blocked}=JSON.parse((await bounded(lines.next(),30000)).value);
  assert.match(origin,/^http:\/\/127\.0\.0\.1:[0-9]+$/);
  assert.equal(new URL(uri).protocol,"file:");
  stage="pairing";
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM});
  const page=await browser.newPage({viewport:{width:1440,height:960},locale:"zh-CN"});
  page.setDefaultTimeout(12000);
  page.on("pageerror",()=>errors++);
  await page.route("**/*",route=>{
    const url=route.request().url();
    return url===uri || new URL(url).origin===origin?route.continue():route.abort();
  });
  await page.goto(uri,{waitUntil:"commit"});
  await page.locator("main").waitFor();
  assert.equal(new URL(page.url()).origin,origin);
  for (const id of [mixed,blocked]) {
    const ready=id===mixed;
    stage=ready?"mixed plan":"blocked plan";
    await page.setViewportSize({width:1440,height:960});
    await page.locator('.nav-item[href="#queue"]').click();
    await page.locator('.queue-item button[data-action="load-plan"][data-value="'+id+'"]').click();
    const rows=page.locator("#preview .candidates > li");
    const stale=rows.filter({has:page.locator('[title="SURVEY_STALE"]')});
    await stale.waitFor();
    assert.equal(await rows.count(),ready?2:1);
    assert.equal(await page.locator('#preview [data-action="launch"]:enabled').count(),ready?1:0);
    if (ready) {
      assert.match(await rows.first().innerText(),/剩余 2 核 · 8,192 MiB/);
      assert.doesNotMatch(await rows.first().innerText(),/可能漏计/);
    }
    for (const width of [1440,390]) {
      await page.setViewportSize({width,height:844});
      const text=await stale.innerText();
      assert.match(text,ready?/CPU 和内存余量待核对 · 计划记录 0 项预留/:
        /剩余 2 核 · 4,096 MiB · 计划记录 1 项预留/);
      assert.doesNotMatch(text,/剩余 4 核|12,288 MiB/);
      assert.match(text,/可能漏计同机其他入口/);
      assert.match(text,/另行批准刷新环境和存储后再预览/);
      assert(await stale.evaluate(node=>node.scrollWidth<=node.clientWidth+1));
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    }
    stage="review node without refreshing";
    const link=stale.getByRole("link",{name:"核对节点"});
    const destination=await link.getAttribute("href");
    assert.match(destination,/^#nodes\//);
    await link.click();
    await page.locator("#shell:not([aria-busy])").getByText("协作预留与存储预算",{exact:true}).waitFor();
    assert.equal(new URL(page.url()).hash,destination);
  }
  stage="preserve plans";
  await browser.close();
  browser=null;
  child.stdin.end("verify\n");
  assert.equal(await bounded(exit,15000),0);
  assert.equal(errors,0);
  console.log("Stale survey passed · %s · mixed + blocked · 1440 + 390 px",wheel?"wheel":"source");
} catch (err) {
  const line=err.stack?.match(/check-stale-holds\.mjs:(\d+)/)?.[1] || "?";
  console.error("Stale survey failed during %s at line %s",stage,line);
  process.exitCode=1;
} finally {
  if (browser) await browser.close().catch(()=>{});
  if (!child.stdin.writableEnded) child.stdin.end();
  await bounded(exit,5000).catch(()=>child.kill());
}
