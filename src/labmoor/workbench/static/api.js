// The capability is scoped to this tab and to one running controller.
const SLOT = "labmoor.controller";
let bearer = "";

export class LocalError extends Error {
  /** @param {string} code */
  constructor(code) {
    super(code);
    this.name = "LocalError";
    this.code = code;
  }
}

/** @param {string} route @param {object} body @param {boolean} [cohort] @returns {Promise<unknown>} */
async function post(route, body, cohort=false) {
  /** @type {Record<string,string>} */
  const headers = {"Content-Type": "application/json", "X-LabMoor": "workbench"};
  if (bearer) headers.Authorization = "Bearer " + bearer;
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
    if (!text.startsWith(prefix) || !text.endsWith("}")) throw new LocalError("COHORT_CHANGED");
    const raw=text.slice(prefix.length,-1);
    try { return {value:JSON.parse(raw),raw}; }
    catch { throw new LocalError("COHORT_CHANGED"); }
  }
  const packet = await response.json().catch(() => { throw new LocalError("CONNECTION_LOST"); });
  if (!response.ok) {
    if (response.status === 401) {
      bearer = "";
      try { sessionStorage.removeItem(SLOT); } catch { /* storage disabled */ }
    }
    throw new LocalError(/^[A-Z][A-Z_0-9]{1,80}$/.test(packet.error) ? packet.error : "LOCAL_ERROR");
  }
  return packet.result;
}

export async function pair() {
  const match = /^#pair=([a-f0-9]{64})$/.exec(location.hash);
  if (match) {
    history.replaceState(null, "", "/");
    const value = /** @type {{bearer:string}} */ (await post("/v1/pair", {code:match[1]}));
    bearer = value.bearer;
    try { sessionStorage.setItem(SLOT, bearer); } catch { /* page lifetime only */ }
  } else {
    try { bearer = sessionStorage.getItem(SLOT) || ""; } catch { /* require new pairing */ }
  }
  if (!bearer) throw new LocalError("SESSION_REQUIRED");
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

/** @param {CohortDesign} design @param {string} reviewed */
export async function cohortEvidence(design,reviewed) {
  const body={action:"series-cohort",args:{design,reviewed}};
  return /** @type {{value:CohortEvidence;raw:string}} */ (await post("/v1/action",body,true));
}
