/** Actual local service and isolated Chromium, synthetic data only.
 * LABMOOR_TEST_PYTHON=/absolute/python node tools/check-tensorboard.mjs --source
 * Or use --require-wheel with an installed candidate. LABMOOR_TEST_SHOTS is optional.
 */
import {strict as assert} from "node:assert";
import {spawnSync} from "node:child_process";
import {createHash} from "node:crypto";
import {existsSync,lstatSync,mkdirSync,mkdtempSync,readFileSync,realpathSync,rmSync,writeFileSync} from "node:fs";
import {tmpdir} from "node:os";
import {isAbsolute,join,resolve,sep} from "node:path";
import {pathToFileURL} from "node:url";
import {chromium} from "playwright-core";

import {browserOptions} from "./controller-releases.mjs";
const {source,schema}=browserOptions(26);
const root=resolve("src");
const python=process.env.LABMOOR_TEST_PYTHON || (source?
  resolve(process.platform==="win32"?".venv/p00q-dev/Scripts/python.exe":".venv/bin/python"):"");
assert(isAbsolute(python) && existsSync(python),"Set LABMOOR_TEST_PYTHON to the selected interpreter");
const shots=process.env.LABMOOR_TEST_SHOTS;
if (shots) assert(isAbsolute(shots) && !/^[/\\]{2}/.test(shots) && lstatSync(shots).isDirectory());
assert(!process.env.DEBUG && !process.env.PWDEBUG);
const base=mkdtempSync(join(tmpdir(),"lm-events-"));
const home=join(base,"本机 & 数值");
const env=Object.fromEntries(["SystemRoot","WINDIR","COMSPEC","PATHEXT","PROCESSOR_ARCHITECTURE",
  "ProgramFiles","SYSTEMDRIVE"].filter(k=>process.env[k]).map(k=>[k,process.env[k]]));
Object.assign(env,{HOME:base,USERPROFILE:base,APPDATA:base,LOCALAPPDATA:base,
  TEMP:base,TMP:base,TMPDIR:base,LC_ALL:"C.UTF-8"});
const entry=source?["-c","import sys;sys.path.insert(0,sys.argv.pop(1));"+
  "from labmoor.cli import main;sys.exit(main())",root]:["-m","labmoor"];

const sha=data=>createHash("sha256").update(data).digest("hex");
const desktop={width:1440,height:985},mobile={width:390,height:844};
let started=false,opening=false,browser,page,stage="preflight";
const since=Date.now();
const issues=[],actions=[];
function step(label) {
  stage=label;
  console.log("TensorBoard · %s at %d ms",stage,Date.now()-since);
}
function run(args) {
  const result=spawnSync(python,["-I","-B","-X","utf8",...args],{
    cwd:base,env,windowsHide:true,timeout:60000,encoding:"utf8",stdio:["ignore","pipe","pipe"]
  });
  assert.equal(result.status,0);
  return JSON.parse(result.stdout);
}
function cli(...args) {
  const result=run([...entry,"controller","--home",home,...args]);
  assert.equal(result.ok,true);
  return result;
}
function identity() {
  return run(["-c",`
import json,sys
from pathlib import Path
from importlib import metadata
source=sys.argv[1]
if source: sys.path.insert(0,source)
import labmoor
from labmoor import capabilities
from labmoor.controller import identity,SCHEMA
file=Path(labmoor.__file__).resolve()
assert sys.flags.isolated and sys.flags.dont_write_bytecode and SCHEMA==${schema}
if source:
    assert capabilities.edition()=="development" and file==(Path(source)/"labmoor"/"__init__.py").resolve()
else:
    dist=metadata.distribution("labmoor")
    assert capabilities.edition()=="candidate" and dist.version==labmoor.__version__ and dist.read_text("WHEEL")
    assert file==Path(dist.locate_file("labmoor/__init__.py")).resolve()
    assert file.is_relative_to(Path(sys.prefix).resolve())
print(json.dumps(dict(version=labmoor.__version__,build=identity.build())))
`,source?root:""]);
}
function start() {
  opening=true;
  const service=cli("start");
  started=true;
  opening=false;
  assert.equal(service.service,"ONLINE");
  assert.equal(service.schema,schema);

  return service;
}
function stop() {
  assert.equal(cli("stop").service,"STOPPED");
  started=false;
}
function file(name,data) {
  const path=join(base,name);
  writeFileSync(path,data,{flag:"wx"});
  return {path,bytes:Buffer.from(data),sha:sha(data)};
}
const action=name=>page.locator('[data-action="'+name+'"]:visible').first().click();
const find=selector=>page.locator(selector);
const details=id=>cli("series-info","--series",id);
const status=state=>find('.measure-record [data-series-state="'+state+'"]').waitFor();
const count=name=>actions.filter(a=>a.name===name).length;

const main="#shell:not([aria-busy])";
const form="#preview-form";
const accept="#dialog[open] #dialog-approve";
const budget=()=>cli("series-list").budget;
let intercept=null,downloads=0;

async function fits() {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1 &&
    [...document.querySelectorAll("#dialog[open] .dialog-body, .preview-grid, .preview-hash, #preview-result, #event-map li, .event-catalog, .event-mapping")]
      .every(e=>e.scrollWidth<=e.clientWidth+1)));
}

async function capture(name,focus="") {
  await fits();
  if (!shots) return;
  await find("#notice.show").waitFor({state:"hidden"});
  if (focus) await find(focus).evaluate(e=>e.scrollIntoView({block:"start"}));
  else await page.evaluate(()=>scrollTo(0,0));
  assert(!/(#pair=|bearer |file:|127\.0\.0\.1|private-filename)/i.test(await find("body").innerText()));
  const png=await page.screenshot({animations:"disabled",mask:[find(".nav-foot .local small:last-child")],
    maskColor:"#152f3a",fullPage:!focus && !name.includes("mobile")});
  writeFileSync(join(shots,"events-"+name+".png"),png,{flag:"wx",mode:0o600});
}

async function ready() {
  await find(main+" .local-workspace").waitFor();
  assert.equal(await find("#local-warning:not(:empty)").count(),0);
  assert.deepEqual(issues,[]);
}

async function pair() {
  const {launcher}=cli("open","--no-browser");
  assert.match(launcher,/^research\/sessions\/open-[a-f0-9]{16}\.html$/);
  page=await browser.newPage({viewport:desktop,locale:"zh-CN",serviceWorkers:"block"});
  page.setDefaultTimeout(20000);
  page.on("pageerror",()=>issues.push("page"));
  page.on("dialog",async d=>{issues.push("dialog");await d.dismiss();});
  page.on("download",()=>downloads++);
  const launch=pathToFileURL(join(home,launcher)).href;
  let origin="";
  await page.context().route("**/*",async route=>{
    try {
      const req=route.request(),url=new URL(req.url());
      if (url.protocol==="file:") {
        assert(url.href===launch && req.method()==="GET");
        return route.continue();
      }
      if (url.protocol==="blob:") {
        assert(url.origin===origin);
        return route.continue();
      }
      assert(url.protocol==="http:" && url.hostname==="127.0.0.1" && !url.search && !url.username && !url.password);
      origin ||= url.origin;
      assert.equal(url.origin,origin);
      if (req.method()==="POST") assert(["/v1/action","/v1/session","/v1/pair"].includes(url.pathname));
      if (url.pathname==="/v1/action") {
        const {action:name,args}=req.postDataJSON();
        assert(!/private-filename|lm-events-|未发标签|opaque-private|step\/split_train\/precision/i.test(req.postData()));
        assert(["health","projects","tasks","plans","series-list","series-info","series-create","series-append",
          "series-pause","series-resume","series-curve","series-data","file-preview-start","file-preview-append",
          "file-preview-drop","file-preview-read"].includes(name));
        const size=args.data?Buffer.from(args.data,"base64").length:0;
        assert(size<=49152);
        if (name==="file-preview-start") assert.deepEqual(Object.keys(args).sort(),
          ["kind","mappings","omit_zero_lr","restart_at","sha256","size"]);
        if (name==="file-preview-append") assert.deepEqual(Object.keys(args).sort(),["data","id","offset"]);
        if (name==="file-preview-read") assert.deepEqual(Object.keys(args).sort(),["digest","id","offset","part"]);
        actions.push({name,offset:args.offset,size,part:args.part,input:name==="file-preview-start"?args:null});
        if (intercept && await intercept(route,name,args)) return;
      }
      await route.continue();
    } catch {
      issues.push("route");
      await route.abort().catch(()=>{});
    }
  });
  await page.goto(launch,{waitUntil:"commit"});
  await ready();
  assert(page.url()===origin+"/");
}

async function library() {
  if (await find("#menu-open").isVisible()) await action("menu");
  await find('nav a[href="#measurements"]').click();
  await find(main+" #series-import").waitFor();
  await ready();
}

async function enter() {
  await find('main a[href="#filepreview"]').click();
  await find(main+" "+form).waitFor();
  await ready();
  assert.equal(await find("#preview-kind").inputValue(),"csv");
  assert.equal(await find('#preview-kind option[value="event-catalog"],#preview-kind option[value="tensorboard"]').count(),2);
  await fits();
}

async function select(data,kind,options={}) {
  const before=count("file-preview-start");
  await find("#preview-kind").selectOption(kind);
  await find("#preview-source").setInputFiles(data.path);
  if (kind==="tensorboard") {
    await find(form+" [name=starts]").fill(options.starts || "");
    await find(form+" [name=omit]").setChecked(!!options.omit);
  }
  if (kind==="tensorboard") await find(form+" [name=tags]").fill((options.mapping || []).join("\n"));
  assert.equal(count("file-preview-start"),before);
  assert.equal(await find("#preview-result > *").count(),0);
}

async function confirm(data,cancel=false) {
  const before=count("file-preview-start");
  await find(form+" button[type=submit]").press("Enter");
  await find(accept).waitFor();
  assert.equal(count("file-preview-start"),before);
  assert.equal(await find("#dialog[open] .measure-sha").innerText(),data.sha);
  assert((await find("#dialog").innerText()).includes("整个二进制原件"));
  await privateUI();
  assert(await find(accept).isDisabled());
  await fits();
  if (cancel) {
    await page.keyboard.press("Escape");
    await ready();
    assert.equal(count("file-preview-start"),before);
  } else {
    await find("#dialog[open] #acknowledge").check();
    await find(accept).click();
  }
}

async function completed(data,expected) {
  await find(main+" #preview-import").waitFor();
  await ready();
  await fits();
  const values=await find("#preview-result .preview-hash code").allTextContents();
  assert.equal(values[0],data.sha);
  assert.match(values[1],/^[0-9a-f]{64}$/);
  assert.deepEqual(values,[data.sha,expected.digest,expected.output.sha256,expected.provenance.sha256]);
  assert.equal(await find(".preview-coverage li").count(),expected.groups.length);
  assert(!/opaque-private|private-filename/i.test(await find("#preview-result").innerText()));
  assert(await find("#preview-result").evaluate(e=>document.activeElement===e));
}

async function failure(code) {
  await find(main+' #preview-result [role="alert"]').waitFor();
  assert((await find("#preview-result").innerText()).includes(code));
  assert.equal(await find("#preview-import,#preview-result [data-action=preview-output]").count(),0);
  await ready();
  await fits();
}

async function acceptImport(label,expected,{pause=false,cancel=false}={}) {
  const writes=count("series-create");
  await find("#preview-import [name=label]").fill(label);
  await find("#preview-import button").click();
  await find(accept).waitFor();
  assert.equal(await find("#dialog[open] .measure-sha").innerText(),expected);
  assert(await find(accept).isDisabled());
  assert.equal(count("series-create"),writes);
  await fits();
  if (cancel) {
    await page.keyboard.press("Escape");
    await ready();
    assert.equal(count("series-create"),writes);
    return;
  }
  if (pause) await find("#series-first").check();
  await find("#dialog[open] #acknowledge").check();
  await find(accept).click();
}

function conversion(data,options={}) {
  const args=[...entry,"controller","tensorboard-convert","--file",data.path];
  if (options.starts) for (const n of options.starts.split(",")) args.push("--restart-at",n);
  if (options.omit) args.push("--omit-zero-lr");
  for (const value of options.mapping || []) args.push("--map",value);
  return {args,preview:run([...args,"--json"]).preview};
}

async function both(reference) {
  const {args,preview}=reference;
  const target=join(base,"事件核对");
  mkdirSync(target,{mode:0o700});
  for (const part of ["output","provenance"]) {
    const promised=page.waitForEvent("download");
    await action("preview-"+part);
    const saved=await promised;
    const expected=preview[part];
    assert.equal(saved.suggestedFilename(),expected.file);
    const content=readFileSync(await saved.path());
    assert.equal(content.length,expected.size);
    assert.equal(sha(content),expected.sha256);
    writeFileSync(join(target,expected.file),content,{flag:"wx",mode:0o600});
    await ready();
  }
  assert.equal(run([...args,"--verify",target,"--accept",preview.digest,"--json"]).verified,true);
  return join(target,preview.output.file);
}

const tags=()=>find("[name=tags]");
const starts=()=>find("[name=starts]");
const omit=()=>find("[name=omit]");
const lastInput=()=>actions.findLast(a=>a.name==="file-preview-start").input;
const first=()=>find("#event-map [name=split-1]");
const secretTag="step/split_train/precision";
function reseal(receipt) {
  delete receipt.digest;
  receipt.digest=sha(JSON.stringify(receipt,(_,v)=>v && typeof v==="object" && !Array.isArray(v)?
    Object.fromEntries(Object.keys(v).sort().map(key=>[key,v[key]])):v));
}
async function privateUI() {
  const text=await find("body").innerText();
  assert(!/private-filename|opaque-private|未发标签/i.test(text) && !text.includes(secretTag));
}

// Use the existing report writer. All subsequent edits are on these temporary synthetic bytes.
function fixtures() {
  const {sourceFile,otherFile}=run(["-c",`
from pathlib import Path
import json,sys
if sys.argv[1]: sys.path.insert(0,sys.argv[1])
from labmoor.research.scalars import file
rows=[dict(step=i,split="validation",accuracy=.75) if i%2 else
      dict(step=i,split="train",loss=.5,precision=.25,lr=.125 if i else 0.0)
      for i in range(1024)]
a,b=Path("训练.events"),Path("补充.events")
a.write_bytes(file(rows,0)[1])
b.write_bytes(file([dict(step=0,split="train",loss=.125)],0)[1])
print(json.dumps(dict(sourceFile=a.name,otherFile=b.name)))
`,source?root:""]);
  const frames=filename=>{
    const data=readFileSync(join(base,filename));
    const list=[];
    for (let offset=0;offset<data.length;) {
      const end=offset+16+Number(data.readBigUInt64LE(offset));
      assert(end<=data.length);
      list.push(data.subarray(offset,end));
      offset=end;
    }
    return list;
  };
  const [header,a,b,...rest]=frames(sourceFile);
  const [,changed]=frames(otherFile);
  assert.equal(rest.length,1022);
  const make=(name,items)=>file("events.out.tfevents.private-filename-"+name,Buffer.concat(items));
  const broken=Buffer.from(a);
  broken[broken.length-1]^=1;
  return {
    empty:make("空",[header]),
    crc:make("校验",[header,broken]),
    conflict:make("冲突",[header,a,changed]),
    small:make("标签",[header,a,b]),
    full:make("多片段",[header,a,a,b,rest[0],a,b,...rest])
  };
}

async function capabilities(initial) {
  step("simulated older health, require both capabilities");
  for (const missing of ["tensorboard-scalars-1","metrics-preview-1"]) {
    intercept=async(route,name)=>{
      if (name!=="health") return false;
      intercept=null;
      const response=await route.fetch({maxRedirects:0,maxRetries:0});
      const body=await response.json();
      assert(body.result.features.includes(missing));
      body.result.features=body.result.features.filter(v=>v!==missing);
      await route.fulfill({response,json:body});
      return true;
    };
    await page.reload();
    await ready();
    if (missing==="tensorboard-scalars-1") {
      assert.equal(await find("#preview-kind option").count(),4);
      assert.equal(await find("#event-privacy,#event-options").count(),0);
    } else {
      assert.equal(await find("#preview-kind, [href='#filepreview']").count(),0);
    }
  }
  await page.reload();
  await ready();
  assert.equal(await find("#preview-kind option").count(),6);
  assert.deepEqual(budget(),initial);
}

async function catalog(data) {
  const cliResult=run([...entry,"controller","tensorboard-convert","--file",data.path,"--catalog","--json"]).catalog;
  const before=count("file-preview-read");
  await confirm(data);
  await find(main+" .event-catalog").waitFor();
  assert.deepEqual(lastInput(),{kind:"event-catalog",size:data.bytes.length,sha256:data.sha,
    mappings:null,restart_at:[],omit_zero_lr:false});
  assert.equal(count("file-preview-read"),before);
  assert.equal(await find("#preview-import,.preview-artifacts").count(),0);
  assert.equal(await find("#event-map li").count(),cliResult.tags.length);
  assert.deepEqual(await find("#preview-result .preview-hash code").allTextContents(),[data.sha,cliResult.digest]);
  assert.deepEqual(await find("#event-map code").allTextContents(),cliResult.tags.map(t=>t.sha256));
  await privateUI();
  await ready();
  await fits();
  return cliResult;
}

async function catalogs(files,initial) {
  step("whole-file consent, CRC refusal and valid empty catalog");
  await select(files.crc,"event-catalog");
  await confirm(files.crc,true);
  await confirm(files.crc);
  await failure("TENSORBOARD_CRC");
  await select(files.empty,"event-catalog");
  await catalog(files.empty);
  assert.equal(await find('[data-action="preview-default"]').count(),0);
  await select(files.empty,"tensorboard");
  await confirm(files.empty);
  await failure("TENSORBOARD_EMPTY");
  await select(files.conflict,"tensorboard",{omit:true});
  await confirm(files.conflict);
  await failure("TENSORBOARD_CONFLICT");
  step("catalog labels · reject a non-public name even if receipt is recomputed");
  await select(files.small,"event-catalog");
  intercept=async(route,name)=>{
    if (name!=="file-preview-append") return false;
    intercept=null;
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    const packet=await response.json(),receipt=packet.result.preview;
    assert.equal(receipt.tags[2].name,null);
    receipt.tags[2].name=secretTag;
    reseal(receipt);
    await route.fulfill({response,json:packet});
    return true;
  };
  await confirm(files.small);
  await failure("PREVIEW_CHANGED");
  await privateUI();
  const {tags:all}=await catalog(files.small);
  assert.deepEqual(all.map(t=>t.name),["step/split_train/loss","step/split_train/lr",null,
    "step/split_validation/accuracy"]);
  assert.equal(all[2].sha256,sha(secretTag));
  assert((await find(".event-catalog").innerText()).includes("名称已隐藏"));
  await capture("catalog","#preview-result");
  step("automatic mapping of LabMoor train and validation, no implicit upload");
  const before=count("file-preview-start");
  await action("preview-default");
  await ready();
  assert.equal(await find("#preview-kind").inputValue(),"tensorboard");
  assert.equal(await tags().inputValue(),"");
  assert.equal(count("file-preview-start"),before);
  await omit().check();
  const reference=conversion(files.small,{omit:true});
  await confirm(files.small);
  await completed(files.small,reference.preview);
  assert.equal(reference.preview.ignored.unmapped,1);
  assert.equal(reference.preview.ignored.zero_lr,1);
  assert.deepEqual(reference.preview.groups.map(g=>g.split),["train","val"]);
  assert.equal(await find(".event-mapping li").count(),3);
  await action("preview-close");
  await ready();
  assert.deepEqual(budget(),initial);
}

const choose=(tag,kind,value)=>find('#event-map [name="'+kind+'-'+tag+'"]').selectOption(value);
const mapped=["1:train:loss","2:train:lr","3:val:f1","4:val:accuracy"];
async function apply(values) {
  const before=count("file-preview-start");
  for (const row of values) {
    const [tag,split,metric]=row.split(":");
    await choose(tag,"split",split);
    await choose(tag,"metric",metric);
  }
  await find('[data-action="preview-tags"]').press("Enter");
  await ready();
  assert.equal(await tags().inputValue(),values.join("\n"));
  assert.equal(count("file-preview-start"),before);
  assert(await tags().evaluate(el=>el===document.activeElement));
}

async function mappings({small,full},initial) {
  step("390 px · paired selections, duplicate targets and file switch");
  await page.locator('.toolbar [data-action="theme"]').click();
  await page.setViewportSize(mobile);
  await select(small,"tensorboard");
  await action("preview-catalog");
  await ready();
  await catalog(small);
  await capture("catalog-mobile","#preview-progress");
  await first().selectOption("val");
  await action("preview-tags");
  assert((await find("#event-map-status").innerText()).includes("同时选择"));
  await choose(1,"metric","loss");
  await choose(2,"split","val");
  await choose(2,"metric","loss");
  await action("preview-tags");
  assert((await find("#event-map-status").innerText()).includes("已被选择"));
  await apply(mapped);
  await omit().check();
  await starts().fill("5");
  await find("#preview-source").setInputFiles(full.path);
  assert.equal(await tags().inputValue(),"");
  assert.equal(await starts().inputValue(),"");
  assert(!await omit().isChecked());
  assert((await find("#event-bound").innerText()).includes("已更换文件"));
  step("source binding after catalog · changed bytes without a file input event");
  await action("preview-catalog");
  await ready();
  await catalog(full);
  await apply(mapped);
  const before=count("file-preview-start");
  await find("#preview-source").evaluate(field=>{
    const updated=new DataTransfer();
    updated.items.add(new File(["modified"],"private-filename"));
    field.files=updated.files;
  });
  await find(form+" button[type=submit]").press("Enter");
  await failure("EVENT_SOURCE_CHANGED");
  assert.equal(count("file-preview-start"),before);
  await select(small,"tensorboard",{mapping:["4:val:accuracy","1:val:accuracy"]});
  await confirm(small);
  await failure("TENSORBOARD_MAPPING");
  await tags().fill("3:val:epoch");
  await confirm(small);
  await failure("TENSORBOARD_NUMBER");
  await select(full,"tensorboard",{omit:true});
  await confirm(full);
  await failure("SERIES_ORDER");
  await starts().fill("6,10000");
  await confirm(full);
  await failure("TENSORBOARD_RESTART");
  assert.deepEqual(budget(),initial);
}

async function transfers({full},initial) {
  step("explicit mapping, repeat, restart and zero LR omission");
  const options={mapping:mapped,omit:true,starts:"6"};
  const reference=conversion(full,options),{preview}=reference;
  assert.equal(preview.groups.length,4);
  assert.equal(preview.duplicates,2);
  assert.equal(preview.ignored.zero_lr,3);
  assert(preview.output.size>49152 && preview.provenance.size>49152);
  await select(full,"event-catalog");
  await catalog(full);
  await apply(mapped);
  await starts().fill(options.starts);
  await omit().check();
  await capture("mapping-mobile","#event-options");
  // A valid digest alone cannot replace the previously reviewed tag identities.
  intercept=async(route,name)=>{
    if (name!=="file-preview-append") return false;
    const response=await route.fetch({maxRedirects:0,maxRetries:0});
    const packet=await response.json(),receipt=packet.result.preview;
    if (receipt) {
      intercept=null;
      receipt.mapping.tags[0].sha256=receipt.mapping.tags[1].sha256;
      reseal(receipt);
    }
    await route.fulfill({response,json:packet});
    return true;
  };
  await confirm(full);
  await failure("PREVIEW_CHANGED");
  assert.equal(downloads,0);
  assert.deepEqual(budget(),initial);
  await confirm(full);
  await completed(full,preview);
  assert.deepEqual(lastInput(),{kind:"tensorboard",size:full.bytes.length,sha256:full.sha,
    mappings:mapped,restart_at:[6],omit_zero_lr:true});
  assert.deepEqual(await find(".event-mapping code").allTextContents(),preview.mapping.tags.map(t=>t.sha256));
  await capture("review-mobile","#preview-progress");
  await page.setViewportSize(desktop);
  await capture("review","#preview-result");
  step("two downloads verified against the CLI and original frame bytes");
  const rows=await both(reference);
  assert.equal(downloads,2);
  const raw=readFileSync(join(base,"事件核对","provenance.json"));
  assert(!raw.includes(secretTag) && !raw.includes("private-filename"));
  const proof=JSON.parse(raw);
  assert.equal(proof.source.sha256,full.sha);
  assert.equal(proof.lines.length,preview.output.rows);
  for (const origin of proof.source_frames) {
    assert.equal(sha(full.bytes.subarray(origin.offset,origin.offset+origin.length)),origin.sha256);
  }
  assert.deepEqual(proof.lines[0].fields.loss.map(p=>[p.frame,p.index,p.encoding]),
    [[2,1,"simple32"],[3,1,"simple32"]]);
  assert.deepEqual(budget(),initial);
  assert.equal(count("series-create"),0);
  step("separate JSONL approval, decline then pause and resume");
  await acceptImport("未发标签",preview.output.sha256,{cancel:true});
  assert.deepEqual(budget(),initial);
  await page.setViewportSize(mobile);
  await acceptImport("标量复测",preview.output.sha256,{pause:true});
  await status("PAUSED");
  await ready();
  const record=cli("series-list").items[0];
  assert.equal(record.sha256,preview.output.sha256);
  assert.equal(record.format,"jsonl");
  assert.equal(record.size,preview.output.size);
  assert(record.received>0 && record.received<record.size);
  assert.equal(budget().reserved,record.size-record.received);
  await find("#series-import input[type=file]").setInputFiles(rows);
  await find("#series-import button").click();
  await find("#dialog[open] #acknowledge").check();
  await find(accept).click();
  await status("READY");
  await ready();
  const stored=details(record.id).series;
  assert.equal(stored.sha256,preview.output.sha256);
  assert.equal(stored.rows,preview.output.rows);
  assert.equal(budget().used,preview.output.size);
  assert.equal(budget().reserved,0);
  assert.equal(count("series-create"),1);
}

async function test() {
  const code=identity();
  assert.equal(cli("init").schema,schema);
  const service=start();
  assert.equal(service.version,code.version);
  assert.equal(service.build,code.build);
  console.log("%s %s · build %s",source?"Checkout":"Wheel",code.version,code.build);
  browser=await chromium.launch({headless:true,chromiumSandbox:true,executablePath:process.env.LABMOOR_CHROMIUM,
    env,timeout:30000,args:["--disable-background-networking","--disable-component-update","--disable-sync","--no-proxy-server",
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]});
  console.log("Chromium %s",browser.version());
  await pair();

  const initial=budget();
  assert.equal(initial.count,0);
  const files=fixtures();
  await library();
  const previewEntry=find('.preview-entry:has(a[href="#filepreview"])');
  assert.equal(await previewEntry.count(),1);
  assert((await previewEntry.innerText()).includes("TensorBoard"));
  await enter();
  await capabilities(initial);
  await catalogs(files,initial);
  await mappings(files,initial);
  await transfers(files,initial);
  assert.equal(cli("tasks").items.length,0);
  assert.equal(cli("projects").projects.length,0);
  assert.equal(cli("series-list").items.length,1);
  assert.deepEqual(issues,[]);
  await page.close();
  stop();
  console.log("Verified private event catalog, mappings, CLI-verified artifacts, independent JSONL approval and exact resume.");
}

try {
  await test();
} catch (error) {
  // Do not log selected file bytes, private paths, request contents or session data.
  console.error("TensorBoard browser failure at %s (%s)",stage,error.name);
  if (error instanceof assert.AssertionError) console.error("Assertion %s",error.operator);
  const frames=String(error.stack || "").matchAll(/check-tensorboard\.mjs:(\d+):/g);
  console.error("Script lines %s",Array.from(frames,m=>m[1]).join(", "));
  process.exitCode=1;
} finally {
  await browser?.close();
  if (started || opening) {
    try {stop();} catch {console.error("Stop not verified");process.exitCode=1;}
  }
  if (!started && !opening && realpathSync(base).startsWith(realpathSync(tmpdir())+sep+"lm-events-")) {
    rmSync(base,{recursive:true});
  }
}
