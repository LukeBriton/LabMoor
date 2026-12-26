/** Real Chromium and research HTTP with an in-process synthetic transport, no SSH.
 * node tools/check-storage-numbers.mjs
 * LABMOOR_TEST_PYTHON=/installed/python node tools/check-storage-numbers.mjs --require-wheel
 * The fixture interpreter also needs the existing test dependency pytest.
 */
import {strict as assert} from "node:assert";
import {spawn} from "node:child_process";
import {existsSync} from "node:fs";
import {join} from "node:path";
import {createInterface} from "node:readline";
import {fileURLToPath} from "node:url";
import {chromium} from "playwright-core";

const root=fileURLToPath(new URL("../",import.meta.url));
const wheel=process.argv.includes("--require-wheel");
const dev=join(root,".venv/p00q-dev",process.platform==="win32"?"Scripts/python.exe":"bin/python");
const python=process.env.LABMOOR_TEST_PYTHON || (existsSync(dev)?dev:"python");
if (process.argv.slice(2).some(x=>x!=="--require-wheel") || (wheel && !process.env.LABMOOR_TEST_PYTHON)) {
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
if sys.argv[2]=="source":
    assert Path(labmoor.__file__).resolve()==repo/"src/labmoor/__init__.py"
else:
    dist=metadata.distribution("labmoor")
    file=Path(labmoor.__file__).resolve()
    assert dist.read_text("WHEEL") and dist.version==labmoor.__version__
    assert file==Path(dist.locate_file("labmoor/__init__.py")).resolve()
    assert file.is_relative_to(Path(sys.prefix).resolve()) and repo/"src" not in file.parents
sys.path.insert(0,str(repo/"tests"))
from test_research_control import Local,transport
from test_research_reading import advance
from test_research_download import Output
from test_agent_storage_numbers import index
from test_workbench_http import live
from labmoor.research import object_reader,views
with TemporaryDirectory(prefix="lm-numbers-") as folder:
    peer=Local(Path(folder))
    with patch.object(transport,"_run",side_effect=peer.receive):
        peer.setup()
        first=Output(peer,size=object_reader.RANGE+1)
        with patch.object(transport,"_run",side_effect=first.read):
            ticket=advance(first.app,first.open())
            first.app.handle("stop",dict(ticket=ticket["ticket"]))
            first.app.reader.close()
            assert first.row()["pending"]==1 and first.row()["state"]=="PARTIAL"
        peer.events.clear()
        peer.live=True
        peer.payloads={"metrics.json":b'{"loss":0.5}'}
        big=index(peer,2**53+1)
        metrics=Output(peer,kind="artifact",existing_run=big)
        before=len(peer.commands)
    def receive(argv,payload,timeout,**limits):
        if "object_limit" in limits:
            selected=metrics if json.loads(payload)["object"]["kind"]=="artifact" else first
            return selected.read(argv,payload,timeout,**limits)
        return peer.receive(argv,payload,timeout,**limits)
    with patch.object(transport,"_run",side_effect=receive), live(peer.home) as app:
        data=views.index(peer.home)
        expected=dict(storage=str(data["nodes"][0]["budget"]["storage"]),
                      pending=str(data["sync"]["pending_bytes"]))
        print(json.dumps(dict(uri=app.session.launcher.as_uri(),origin=app.origin,expected=expected)),flush=True)
        assert sys.stdin.readline().strip()=="verify"
        assert [req["offset"] for req in first.calls]==[0,object_reader.RANGE]
        assert first.target.read_bytes()==first.payload and first.row()["verified"]
        assert len(metrics.calls)==1 and metrics.target.read_bytes()==metrics.payload
        assert peer.commands[before:]==["hello","read"]
        assert views.detail(peer.home,big)["metrics"]["values"]["loss"]==0.5
        saved=peer.home/"research"/"locations"/(big+".json")
        assert json.loads(saved.read_bytes())["files"][-1]["bytes"]==2**53+1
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
const lines=createInterface({input:child.stdout})[Symbol.asyncIterator]();
let errors=0,stage="fixture",browser;
child.stderr.on("data",()=>errors++);
child.stdin.on("error",()=>errors++);
const exit=new Promise(resolve=>{
  child.on("error",()=>resolve(2));
  child.on("close",resolve);
});
try {
  const {uri,origin,expected}=JSON.parse((await bounded(lines.next(),30000)).value);
  assert.match(origin,/^http:\/\/127\.0\.0\.1:[0-9]+$/);
  assert.equal(new URL(uri).protocol,"file:");
  stage="pairing";
  browser=await chromium.launch({headless:true,executablePath:process.env.LABMOOR_CHROMIUM});
  const page=await browser.newPage({viewport:{width:1440,height:960},locale:"zh-CN"});
  page.setDefaultTimeout(12000);
  page.on("pageerror",()=>errors++);
  await page.route("**/*",route=>{
    const target=route.request().url();
    return target===uri || new URL(target).origin===origin?route.continue():route.abort();
  });
  await page.goto(uri,{waitUntil:"commit"});
  await page.locator("main").waitFor();
  assert.equal(new URL(page.url()).origin,origin);
  assert(!page.url().includes("pair="));

  stage="actual JSON counters";
  const projected=await page.evaluate(async()=>{
    const {call}=await import("/api.js");
    const data=await call("index",{});
    const page=await call("sync-list",{mode:"checkpoint",page:0,run:null});
    const large=page.items.find(f=>f.state==="INDEXED");
    return {storage:data.nodes[0].budget.storage,pending:page.totals.pending_bytes,
      amount:large.bytes,canDownload:large.can_download};
  });
  assert.deepEqual(projected,{...expected,amount:"9007199254740993",canDownload:false});

  const sync=async()=>{
    await page.locator('.nav-item[href="#sync"]').click();
    await page.locator('a[href="#sync/pending"][aria-current="page"]').waitFor();
    await page.locator("#shell:not([aria-busy])").waitFor();
  };
  const checkpoint=page.locator('.sync-row[data-kind="checkpoint"]');
  const large=checkpoint.filter({hasText:"远端索引"});
  const partial=checkpoint.filter({hasText:"部分取回"});
  stage="exact indexed size on mobile";
  await sync();
  await page.setViewportSize({width:390,height:844});
  assert.equal(await large.locator(".progress-size").innerText(),"0 B / 9007199254740993 B");
  assert.equal(await large.locator(".progress-size").getAttribute("title"),"0 B / 9007199254740993 B");
  assert.equal(await large.locator('button[data-action="download"]').count(),0);
  assert.equal(await large.locator("progress").count(),0);
  assert((await page.locator(".summary-strip").innerText()).includes(expected.pending+" B"));
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));

  stage="offline location round trip";
  await large.locator("a.run-link").click();
  await page.locator('button[data-action="location"]').click();
  await page.locator("dialog[open]").getByText("9007199254740993 B",{exact:true}).waitFor();
  await page.locator("#dialog-approve").click();
  await page.getByText("已保存私有位置记录",{exact:true}).waitFor();
  await page.locator("#dialog-close").click();
  await page.locator("#shell:not([aria-busy])").waitFor();

  stage="raw metrics file and independent text review";
  const metric=page.locator("tr").filter({has:page.locator('input[name="outputs"][value="metrics.json"]')});
  await metric.getByRole("button",{name:"按区间取回"}).click();
  await page.locator("#acknowledge").check();
  await page.locator("#dialog-approve").click();
  await metric.getByRole("button",{name:"核对副本"}).waitFor();
  await metric.getByText("分析需另批补齐文本").waitFor();
  await page.locator("#shell:not([aria-busy])").waitFor();
  stage="decline detail read without parsing a raw copy";
  const selected=metric.locator('input[name="outputs"]');
  assert(await selected.isEnabled());
  await selected.check();
  await page.getByRole("button",{name:"补齐已选文件"}).click();
  await page.locator("dialog[open]").getByText(/按文本进度读取/).waitFor();
  await page.locator("#dialog-close").click();
  await page.locator("#shell:not([aria-busy])").waitFor();
  assert(await page.evaluate(async()=>{
    const {call}=await import("/api.js");
    const d=await call("detail",{run:location.hash.split("/")[1]});
    const item=d.files.find(f=>f.name==="metrics.json");
    return !d.metrics && item.verified && !item.saved_copy;
  }));
  stage="approve text read on the verified tab";
  await page.setViewportSize({width:1440,height:960});
  await sync();
  await page.locator('a[href="#sync/verified"]').click();
  const verified=page.locator('.sync-row[data-kind="artifact"]').filter({hasText:"metrics.json"});
  await verified.getByRole("button",{name:"补齐文本"}).click();
  await page.locator("dialog[open]").getByText(/按文本进度读取/).waitFor();
  await page.locator("#dialog-approve").click();
  await verified.getByRole("button",{name:"补齐文本"}).waitFor({state:"hidden"});
  await page.locator("#shell:not([aria-busy])").waitFor();
  await verified.locator("a.run-link").click();
  await metric.getByRole("button",{name:"导出"}).waitFor();
  assert(await selected.isDisabled());
  assert(await metric.getByRole("button",{name:"核对副本"}).isVisible());

  stage="one-byte remaining and full resume";
  await sync();
  assert.equal(await partial.locator(".progress-size").innerText(),"32 MiB / 32 MiB + 1 B");
  assert.match(await partial.innerText(),/核验 32 MiB · 余 1 B/);
  await partial.locator("a.run-link").click();
  const row=page.locator("tr").filter({hasText:"epoch.pt"});
  await row.getByText("32 MiB + 1 B",{exact:true}).waitFor();
  await row.getByRole("button",{name:"续传"}).click();
  const dialog=page.locator("dialog[open]");
  assert.match(await dialog.innerText(),/32 MiB \+ 1 B · 已核验 32 MiB/);
  assert.match(await dialog.innerText(),/1 B · 每段不超过 32 MiB/);
  await page.locator("#acknowledge").check();
  await page.locator("#dialog-approve").click();
  await row.getByRole("button",{name:"核对副本"}).waitFor();
  await row.getByText("完整核验",{exact:true}).waitFor();

  stage="verify recorded bytes and temporary fixture cleanup";
  await browser.close();
  browser=null;
  child.stdin.end("verify\n");
  assert.equal(await bounded(exit,15000),0);
  assert.equal(errors,0);
  console.log("Storage numbers passed · %s · exact index, dual copies and 1 B resume",wheel?"wheel":"source");
} catch (error) {
  const line=error.stack?.match(/check-storage-numbers\.mjs:(\d+)/)?.[1] || "?";
  console.error("Storage numbers failed during %s at test line %s",stage,line);
  process.exitCode=1;
} finally {
  if (browser) await browser.close().catch(()=>{});
  if (!child.stdin.writableEnded) child.stdin.end();
  await bounded(exit,5000).catch(()=>child.kill());
}
