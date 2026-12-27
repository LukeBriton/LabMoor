// The short bearer stays in one tab. An optional signing key is bound to one service.
import {supported,readKey,removeKey,installKey,answer} from "./returnkey.js";

const SLOT = "labmoor.controller";
const DEVICE = "labmoor.remembered";
let bearer = "", binding = "";
let available = supported(), missingKey = false;
let expires = 0, monotonicEnd = 0, recheck = false;
/** @type {Promise<void>|null} */
let changing = null;

export function browserSession() {
  const ms=Math.min(expires-Date.now(),monotonicEnd-performance.now());
  return {remembered:Boolean(binding) && !missingKey,missingKey,available,seconds:Math.max(0,Math.floor(ms/1000))};
}

// The service can still have a binding after a lost enrollment reply or cleared site data.
// Keep the existing short session and allow deliberate revocation, without renewing it.
export async function checkReturnStorage() {
  if (!bearer || !binding || changing) return;
  const expected=binding;
  const record=available?await readKey().catch(()=>undefined):undefined;
  const missing=record?.binding!==expected;
  if (changing || expected!==binding || missingKey===missing) return;
  missingKey=missing;
  document.dispatchEvent(new Event("labmoor-return-storage"));
}

/** @param {string} token @param {number} seconds @param {string} id */
function session(token,seconds,id) {
  bearer=token;
  expires=Date.now()+1000*seconds;
  monotonicEnd=performance.now()+1000*seconds;
  binding=id;
  missingKey=false;
  recheck=false;
  try {
    if (token) sessionStorage.setItem(SLOT,token);
    else sessionStorage.removeItem(SLOT);
    if (id) sessionStorage.setItem(DEVICE,id);
    else sessionStorage.removeItem(DEVICE);
  } catch { /* memory only */ }
}

/** @param {string} name */
async function storageError(name) {
  available=false;
  if (name) await removeKey(name).catch(()=>{});
  throw new LocalError("BROWSER_STORAGE");
}

/** @param {string} expected */
async function resume(expected) {
  if (!available) throw new LocalError(expected?"BROWSER_STORAGE":"SESSION_REQUIRED");
  const record=await readKey().catch(()=>undefined);
  if (!record || (expected && expected!==record.binding)) {
    throw new LocalError(expected?"BROWSER_CHANGED":"SESSION_REQUIRED");
  }
  const id=record.binding;
  const challenge=/** @type {{nonce:string}} */ (await post("/v1/session",{op:"challenge",binding:id},false,false));
  const proof=await answer(record,challenge.nonce).catch(()=>{throw new LocalError("BROWSER_STORAGE");});
  const reply=/** @type {{bearer:string,seconds:number}} */ (await post("/v1/session",{
    op:"resume",binding:id,nonce:challenge.nonce,proof
  },false,false));
  session(reply.bearer,reply.seconds,id);
}

// Business operations may not be replayed, even on a lost response. Settle any
// browser transition before dispatch, and send each operation at most once.
/** @param {()=>Promise<void>} action */
async function exclusive(action) {
  if (changing) throw new LocalError("BROWSER_CHANGED");
  changing=action();
  try { await changing; }
  finally { changing=null; }
}

async function ensure() {
  if (changing) await changing;
  if (binding && !missingKey && (recheck || browserSession().seconds<=60)) {
    await exclusive(()=>resume(binding));
  }
  if (!bearer) throw new LocalError("SESSION_REQUIRED");
}
document.addEventListener("visibilitychange",()=>{
  if (document.visibilityState==="visible" && binding) recheck=true;
});

export async function rememberBrowser() {
  if (!available) throw new LocalError("BROWSER_STORAGE");
  if (!bearer || binding) throw new LocalError("BROWSER_CHANGED");
  await exclusive(async()=>{
    const info=/** @type {{binding:string,key:string}} */ (await post("/v1/session",{op:"remember"}));
    try {
      await installKey(info.binding,info.key);
      await resume(info.binding);
    } catch (error) {
      // A partial enrollment never silently switches to plaintext browser storage.
      await release(info.binding);
      if (error instanceof LocalError) throw error;
      await storageError(info.binding);
    }
  });
}

/** @param {string} id */
async function release(id) {
  const reply=/** @type {{bearer:string,seconds:number}} */ (await post("/v1/session",{op:"forget",binding:id}));
  const missing=missingKey;
  session(reply.bearer,reply.seconds,"");
  // Cleanup still checks the binding. A missing database does not rule out a fresh opt-in.
  await removeKey(id).catch(()=>{if (!missing) available=false;});
}

export async function forgetBrowser() {
  if (!bearer || !binding) throw new LocalError("BROWSER_CHANGED");
  // Don't renew an unexpired tab just because it is in the overlap period.
  if (browserSession().seconds===0) await ensure();
  await exclusive(()=>release(binding));
}

export class LocalError extends Error {
  /** @param {string} code */
  constructor(code) {
    super(code);
    this.name = "LocalError";
    this.code = code;
  }
}

/** @param {string} route @param {object} body @param {boolean} [cohort] @param {boolean} [authorize] @returns {Promise<unknown>} */
async function post(route, body, cohort=false, authorize=true) {
  if (route==="/v1/action") await ensure();
  const token=authorize?bearer:"";
  /** @type {Record<string,string>} */
  const headers = {"Content-Type": "application/json", "X-LabMoor": "workbench"};
  if (token) headers.Authorization = "Bearer " + token;
  const response = await fetch(route, {
    method: "POST", headers, body: JSON.stringify(body),
    credentials: "omit", mode: "same-origin", cache: "no-store", redirect: "error",
    referrerPolicy: "no-referrer"
  }).catch(() => { throw new LocalError("CONNECTION_LOST"); });
  if (cohort && response.ok) {
    // Keep Python's decimal tokens (including 1.0) for a reproducible evidence download.
    // The paired service emits a single, canonical result envelope. Never save the envelope.
    const text=await response.text().catch(()=>{ throw new LocalError("CONNECTION_LOST"); });
    const prefix='{"result":';
    const action="action" in body?body.action:null;
    const changed=action==="report-series-preview"?"REPORT_SERIES_CHANGED":
      action==="series-select"?"SELECTION_CHANGED":"COHORT_CHANGED";
    if (!text.startsWith(prefix) || !text.endsWith("}")) throw new LocalError(changed);
    const raw=text.slice(prefix.length,-1);
    try { return {value:JSON.parse(raw),raw}; }
    catch { throw new LocalError(changed); }
  }
  const packet = await response.json().catch(() => { throw new LocalError("CONNECTION_LOST"); });
  if (!response.ok) {
    if (response.status===401 && token===bearer) session("",0,"");
    throw new LocalError(/^[A-Z][A-Z_0-9]{1,80}$/.test(packet.error) ? packet.error : "LOCAL_ERROR");
  }
  return packet.result;
}

export async function pair() {
  const match = /^#pair=([a-f0-9]{64})$/.exec(location.hash);
  if (match) {
    history.replaceState(null, "", "/");
    const value = /** @type {{bearer:string}} */ (await post("/v1/pair", {code:match[1]}));
    session(value.bearer,0,"");
  } else {
    try {
      bearer = sessionStorage.getItem(SLOT) || "";
      binding = sessionStorage.getItem(DEVICE) || "";
    } catch { /* return proof may still be available */ }
    if (!bearer) {
      await resume(binding);
      return;
    }
  }
  const expected=binding;
  try {
    const state=/** @type {{remembered:boolean,binding:string|null,seconds:number}} */ (
      await post("/v1/session",{op:"info"})
    );
    session(bearer,state.seconds,state.binding || "");
    await checkReturnStorage();
  } catch (error) {
    if (expected && error instanceof LocalError && error.code==="SESSION_REQUIRED") {
      await resume(expected);
      return;
    }
    throw error;
  }
}

/**
 * @template {keyof ApiMap} K
 * @param {K} action
 * @param {ApiMap[K][0]} args
 * @returns {Promise<ApiMap[K][1]>}
 */
export async function call(action, args) {
  return /** @type {ApiMap[K][1]} */ (await post("/v1/action", {action,args}));
}

// The service selects the controller bundle. Identically named research actions
// have distinct payloads and cannot be used as a fallback when a request fails.
/**
 * @template {keyof ControllerMap} K
 * @param {K} action
 * @param {ControllerMap[K][0]} args
 * @returns {Promise<ControllerMap[K][1]>}
 */
export async function control(action, args) {
  return /** @type {ControllerMap[K][1]} */ (await post("/v1/action", {action,args}));
}

/** @param {ReportSeriesInput} args */
export async function reportSeriesPreview(args) {
  const body={action:"report-series-preview",args};
  return /** @type {{value:ReportSeriesPreview;raw:string}} */ (await post("/v1/action",body,true));
}

/** @param {SelectionDesign} design */
export async function selectionPreview(design) {
  const body={action:"series-select",args:{design}};
  return /** @type {{value:{preview:SelectionPreview};raw:string}} */ (await post("/v1/action",body,true));
}

/** @param {GroupedDesign} design @param {string} reviewed */
export async function cohortEvidence(design,reviewed) {
  const body={action:"steps" in design?"series-select":"series-cohort",args:{design,reviewed}};
  return /** @type {{value:GroupedEvidence;raw:string}} */ (await post("/v1/action",body,true));
}
